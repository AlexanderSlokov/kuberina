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

type evaluatedSnapshot struct {
	nodes              []EffectiveNode
	pods               []UnrolledPod
	groups             []ResolvedGroup
	blueprint          *ir.Blueprint
	nodeLoads          map[string]*NodeLoad
	packMode           string
	memLimits          map[string]ir.NodeMemoryLimits
	overcommitted      []string
	memoryWarnings     []string
	selectorViolations int
	unassigned         int
	gpuViolations      []string
	problems           []string
	inOrder            []InOrderViolation
	spreads            []TopologySpreadGroup
	placedGPU          float64
	capGPU             float64
}

type loadAccumulator struct {
	podMap             map[string]UnrolledPod
	nodeMap            map[string]EffectiveNode
	nodeLoads          map[string]*NodeLoad
	packMode           string
	selectorViolations int
	unassigned         int
	memoryWarnings     []string
}

func evaluatePrepared(
	nodes []EffectiveNode, pods []UnrolledPod, groups []ResolvedGroup,
	blueprint *ir.Blueprint, opts CheckOptions,
) (*Report, error) {
	packMode, err := ResolvePackMemoryBy(opts.PackMemoryBy, blueprint.Metadata.PackMemoryBy)
	if err != nil {
		return nil, err
	}
	snap, err := collectEvaluatedSnapshot(nodes, pods, groups, blueprint, packMode)
	if err != nil {
		return nil, err
	}
	report := buildReport(snap)
	report.HasUsage, report.ClusterDivergence, report.NodeDivergence = ComputeDivergence(
		nodes, pods, blueprint.Solution,
	)
	return report, nil
}

func collectEvaluatedSnapshot(
	nodes []EffectiveNode, pods []UnrolledPod, groups []ResolvedGroup,
	blueprint *ir.Blueprint, packMode string,
) (evaluatedSnapshot, error) {
	nodeLoads := initNodeLoads(nodes)
	selViol, unass, memWarns := accumulateLoads(
		blueprint.Solution, indexPodsByID(pods), indexNodesByName(nodes), nodeLoads, packMode,
	)
	gpuViol, inOrder, spreads, err := evaluateNodeAndOrderChecks(nodes, pods, blueprint, packMode)
	if err != nil {
		return evaluatedSnapshot{}, err
	}
	snap := evaluatedSnapshot{
		nodes: nodes, pods: pods, groups: groups, blueprint: blueprint, nodeLoads: nodeLoads,
		packMode: packMode, memoryWarnings: memWarns, selectorViolations: selViol,
		unassigned: unass, gpuViolations: gpuViol, inOrder: inOrder, spreads: spreads,
	}
	attachLimitAndGPUStats(&snap)
	return snap, nil
}

func attachLimitAndGPUStats(snap *evaluatedSnapshot) {
	memLimits, overcommitted, limitProbs := EvaluateMemoryLimits(
		snap.nodes, snap.pods, snap.blueprint.Solution, snap.blueprint.MemoryLimits,
	)
	snap.memLimits = memLimits
	snap.overcommitted = overcommitted
	snap.problems = append(PlacementProblems(snap.pods, snap.blueprint.Solution, snap.blueprint.Unplaced), limitProbs...)
	snap.placedGPU, snap.capGPU = GPUAllocation(snap.nodes, snap.pods, snap.blueprint.Solution)
}

func evaluateNodeAndOrderChecks(
	nodes []EffectiveNode, pods []UnrolledPod, blueprint *ir.Blueprint, packMode string,
) ([]string, []InOrderViolation, []TopologySpreadGroup, error) {
	gpuViolations, err := DeviceViolations(nodes, pods, blueprint.Solution)
	if err != nil {
		return nil, nil, nil, err
	}
	inOrder, err := checkAdmissionInOrder(blueprint, nodes, pods, packMode)
	if err != nil {
		return nil, nil, nil, err
	}
	spreads, err := EvaluateTopologySpread(nodes, pods, blueprint.Solution)
	if err != nil {
		return nil, nil, nil, err
	}
	return gpuViolations, inOrder, spreads, nil
}

func buildReport(snap evaluatedSnapshot) *Report {
	report := &Report{
		TotalNodes:    len(snap.nodes),
		ActiveNodes:   countActiveNodes(snap.nodeLoads),
		PlacedPods:    len(snap.blueprint.Solution),
		UnplacedPods:  len(snap.blueprint.Unplaced),
		AdmissionMode: snap.blueprint.Metadata.Admission,
		PackMemoryBy:  snap.packMode,
		Nodes:         snap.nodes,
		NodeLoads:     snap.nodeLoads,
	}
	attachConstraintResults(report, snap)
	attachMemoryAndOrder(report, snap)
	return report
}

func attachConstraintResults(report *Report, snap evaluatedSnapshot) {
	report.SelectorViolations = snap.selectorViolations
	report.CapacityOverflow = computeCapacityOverflow(snap.nodes, snap.nodeLoads)
	report.GPUDeviceViolations = snap.gpuViolations
	report.UnassignedPods = snap.unassigned
	report.AffinityViolations = CountAffinityViolations(snap.pods, snap.blueprint.Solution)
	report.TopologySpreads = snap.spreads
	report.PlacementProblems = snap.problems
	report.GangViolations = VerifyGangs(snap.groups, snap.nodes, snap.blueprint.Solution, snap.blueprint.Metadata.Admission)
}

func attachMemoryAndOrder(report *Report, snap evaluatedSnapshot) {
	report.MemoryLimits = snap.memLimits
	report.OvercommittedNodes = snap.overcommitted
	report.MemoryWarnings = snap.memoryWarnings
	report.GPUPlaced = snap.placedGPU
	report.GPUCapacity = snap.capGPU
	report.InOrderViolations = snap.inOrder
}

func checkAdmissionInOrder(
	blueprint *ir.Blueprint, nodes []EffectiveNode, pods []UnrolledPod, packMode string,
) ([]InOrderViolation, error) {
	if blueprint.Metadata.Admission != "in-order" {
		return nil, nil
	}
	return InOrderViolationsForMode(nodes, pods, blueprint.Solution, blueprint.Unplaced, packMode)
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
	solution map[string]string, podMap map[string]UnrolledPod,
	nodeMap map[string]EffectiveNode, nodeLoads map[string]*NodeLoad, packMode string,
) (int, int, []string) {
	acc := &loadAccumulator{podMap: podMap, nodeMap: nodeMap, nodeLoads: nodeLoads, packMode: packMode}
	podIDs := mapKeys(solution)
	sort.Strings(podIDs)
	for _, podID := range podIDs {
		acc.addPlacement(podID, solution[podID])
	}
	return acc.selectorViolations, acc.unassigned, acc.memoryWarnings
}

func (a *loadAccumulator) addPlacement(podID, nodeName string) {
	pod, ok := a.podMap[podID]
	if !ok {
		return
	}
	node, exists := a.nodeMap[nodeName]
	if !exists {
		a.unassigned++
		return
	}
	if warn := addPodToNode(a.nodeLoads[nodeName], pod, a.packMode); warn != "" {
		a.memoryWarnings = append(a.memoryWarnings, warn)
	}
	if !labelsMatchSelector(node.Labels, pod.NodeSelector) {
		a.selectorViolations++
	}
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
