package check

import (
	"sort"

	"github.com/AlexanderSlokov/kuberina/cli/internal/ir"
)

// EvaluateFiles loads infra, workloads, and blueprint from disk and verifies every constraint.
//
// Example:
//
//	report, err := check.EvaluateFiles("infra.yaml", "workloads.yaml", "blueprint.yaml")
func EvaluateFiles(infraPath, workloadsPath, blueprintPath string) (*Report, error) {
	return EvaluateFilesWithOptions(infraPath, workloadsPath, blueprintPath, CheckOptions{})
}

// EvaluateFilesWithOptions loads inputs from disk and verifies constraints using opts.
//
// Example:
//
//	report, err := check.EvaluateFilesWithOptions("infra.yaml", "workloads.yaml", "blueprint.yaml", check.CheckOptions{PackMemoryBy: "limit"})
func EvaluateFilesWithOptions(
	infraPath, workloadsPath, blueprintPath string,
	opts CheckOptions,
) (*Report, error) {
	infra, err := ir.LoadInfrastructure(infraPath)
	if err != nil {
		return nil, err
	}
	workloads, err := ir.LoadWorkloads(workloadsPath)
	if err != nil {
		return nil, err
	}
	blueprint, err := ir.LoadBlueprintDocument(blueprintPath)
	if err != nil {
		return nil, err
	}
	return EvaluateWithOptions(infra, workloads, blueprint, opts)
}

// Evaluate checks all hard and soft constraints of blueprint against infra and workloads.
//
// Example:
//
//	report, err := check.Evaluate(infra, workloads, blueprint)
func Evaluate(infra *ir.Infrastructure, workloads *ir.Workloads, blueprint *ir.Blueprint) (*Report, error) {
	return EvaluateWithOptions(infra, workloads, blueprint, CheckOptions{})
}

// EvaluateWithOptions checks all constraints of blueprint against infra and workloads using opts.
//
// Example:
//
//	report, err := check.EvaluateWithOptions(infra, workloads, blueprint, check.CheckOptions{PackMemoryBy: "usage-p99"})
func EvaluateWithOptions(
	infra *ir.Infrastructure,
	workloads *ir.Workloads,
	blueprint *ir.Blueprint,
	opts CheckOptions,
) (*Report, error) {
	nodes := PreDeductDaemonSets(infra.Nodes, infra.DaemonSets)
	pods, err := UnrollWorkloads(workloads)
	if err != nil {
		return nil, err
	}
	if err := ResolveTargets(pods); err != nil {
		return nil, err
	}
	groups, err := ResolveGroups(pods, workloads.Groups)
	if err != nil {
		return nil, err
	}
	return evaluatePrepared(nodes, pods, groups, blueprint, opts)
}

func evaluatePrepared(
	nodes []EffectiveNode,
	pods []UnrolledPod,
	groups []ResolvedGroup,
	blueprint *ir.Blueprint,
	opts CheckOptions,
) (*Report, error) {
	packMode, err := ResolvePackMemoryBy(opts.PackMemoryBy, blueprint.Metadata.PackMemoryBy)
	if err != nil {
		return nil, err
	}
	nodeLoads := initNodeLoads(nodes)
	selectorViolations, unassigned, memoryWarnings := accumulateLoads(
		blueprint.Solution, indexPodsByID(pods), indexNodesByName(nodes), nodeLoads, packMode,
	)
	gpuViolations, inOrder, spreads, err := evaluateNodeAndOrderChecks(nodes, pods, blueprint)
	if err != nil {
		return nil, err
	}
	memLimits, overcommitted, limitProblems := EvaluateMemoryLimits(
		nodes, pods, blueprint.Solution, blueprint.MemoryLimits,
	)
	problems := append(PlacementProblems(pods, blueprint.Solution, blueprint.Unplaced), limitProblems...)
	placedGPU, capGPU := GPUAllocation(nodes, pods, blueprint.Solution)
	report := buildReport(
		nodes, pods, groups, blueprint, nodeLoads,
		packMode, memLimits, overcommitted, memoryWarnings,
		selectorViolations, unassigned, computeCapacityOverflow(nodes, nodeLoads),
		gpuViolations, problems, inOrder, spreads, placedGPU, capGPU,
	)
	report.HasUsage, report.ClusterDivergence, report.NodeDivergence = ComputeDivergence(
		nodes, pods, blueprint.Solution,
	)
	return report, nil
}

func evaluateNodeAndOrderChecks(
	nodes []EffectiveNode,
	pods []UnrolledPod,
	blueprint *ir.Blueprint,
) ([]string, []InOrderViolation, []TopologySpreadGroup, error) {
	gpuViolations, err := DeviceViolations(nodes, pods, blueprint.Solution)
	if err != nil {
		return nil, nil, nil, err
	}
	inOrder, err := checkAdmissionInOrder(blueprint, nodes, pods)
	if err != nil {
		return nil, nil, nil, err
	}
	spreads, err := EvaluateTopologySpread(nodes, pods, blueprint.Solution)
	if err != nil {
		return nil, nil, nil, err
	}
	return gpuViolations, inOrder, spreads, nil
}

func buildReport(
	nodes []EffectiveNode,
	pods []UnrolledPod,
	groups []ResolvedGroup,
	blueprint *ir.Blueprint,
	nodeLoads map[string]*NodeLoad,
	packMode string,
	memLimits map[string]ir.NodeMemoryLimits,
	overcommitted []string,
	memoryWarnings []string,
	selectorViolations int,
	unassigned int,
	overflow ir.Vector8D,
	gpuViolations []string,
	problems []string,
	inOrder []InOrderViolation,
	spreads []TopologySpreadGroup,
	placedGPU float64,
	capGPU float64,
) *Report {
	return &Report{
		TotalNodes:          len(nodes),
		ActiveNodes:         countActiveNodes(nodeLoads),
		PlacedPods:          len(blueprint.Solution),
		UnplacedPods:        len(blueprint.Unplaced),
		SelectorViolations:  selectorViolations,
		CapacityOverflow:    overflow,
		GPUDeviceViolations: gpuViolations,
		UnassignedPods:      unassigned,
		AffinityViolations:  CountAffinityViolations(pods, blueprint.Solution),
		TopologySpreads:     spreads,
		PlacementProblems:   problems,
		GangViolations:      VerifyGangs(groups, nodes, blueprint.Solution, blueprint.Metadata.Admission),
		AdmissionMode:       blueprint.Metadata.Admission,
		PackMemoryBy:        packMode,
		MemoryLimits:        memLimits,
		OvercommittedNodes:  overcommitted,
		MemoryWarnings:      memoryWarnings,
		GPUPlaced:           placedGPU,
		GPUCapacity:         capGPU,
		InOrderViolations:   inOrder,
		Nodes:               nodes,
		NodeLoads:           nodeLoads,
	}
}

func checkAdmissionInOrder(
	blueprint *ir.Blueprint,
	nodes []EffectiveNode,
	pods []UnrolledPod,
) ([]InOrderViolation, error) {
	if blueprint.Metadata.Admission != "in-order" {
		return nil, nil
	}
	return InOrderViolations(nodes, pods, blueprint.Solution, blueprint.Unplaced)
}

func indexNodesByName(nodes []EffectiveNode) map[string]EffectiveNode {
	out := make(map[string]EffectiveNode, len(nodes))
	for _, n := range nodes {
		out[n.Name] = n
	}
	return out
}

func indexPodsByID(pods []UnrolledPod) map[string]UnrolledPod {
	out := make(map[string]UnrolledPod, len(pods))
	for _, p := range pods {
		out[p.Identity] = p
	}
	return out
}

func initNodeLoads(nodes []EffectiveNode) map[string]*NodeLoad {
	loads := make(map[string]*NodeLoad, len(nodes))
	for _, n := range nodes {
		loads[n.Name] = &NodeLoad{}
	}
	return loads
}

func accumulateLoads(
	solution map[string]string,
	podMap map[string]UnrolledPod,
	nodeMap map[string]EffectiveNode,
	nodeLoads map[string]*NodeLoad,
	packMode string,
) (int, int, []string) {
	selectorViolations := 0
	unassigned := 0
	var memoryWarnings []string
	podIDs := mapKeys(solution)
	sort.Strings(podIDs)
	for _, podID := range podIDs {
		pod, ok := podMap[podID]
		if !ok {
			continue
		}
		nodeName := solution[podID]
		node, exists := nodeMap[nodeName]
		if !exists {
			unassigned++
			continue
		}
		if warn := addPodToNode(nodeLoads[nodeName], pod, packMode); warn != "" {
			memoryWarnings = append(memoryWarnings, warn)
		}
		if !labelsMatchSelector(node.Labels, pod.NodeSelector) {
			selectorViolations++
		}
	}
	return selectorViolations, unassigned, memoryWarnings
}

func addPodToNode(load *NodeLoad, pod UnrolledPod, packMode string) string {
	load.Pods = append(load.Pods, pod.Identity)
	ram, warning := PackedRAM(pod, packMode)
	for d := ir.Dimension(0); d < ir.DimCount; d++ {
		if d == ir.DimRAM {
			load.Used[d] += ram
			continue
		}
		load.Used[d] += pod.Requests[d]
	}
	return warning
}

func computeCapacityOverflow(nodes []EffectiveNode, nodeLoads map[string]*NodeLoad) ir.Vector8D {
	var overflow ir.Vector8D
	for _, node := range nodes {
		used := nodeLoads[node.Name].Used
		for d := ir.Dimension(0); d < ir.DimCount; d++ {
			if used[d] > node.Capacity[d]+floatTolerance {
				overflow[d] += used[d] - node.Capacity[d]
			}
		}
	}
	return overflow
}

func countActiveNodes(nodeLoads map[string]*NodeLoad) int {
	active := 0
	for _, load := range nodeLoads {
		if len(load.Pods) > 0 {
			active++
		}
	}
	return active
}
