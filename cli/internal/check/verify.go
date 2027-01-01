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
	return Evaluate(infra, workloads, blueprint)
}

// Evaluate checks all hard and soft constraints of blueprint against infra and workloads.
//
// Example:
//
//	report, err := check.Evaluate(infra, workloads, blueprint)
func Evaluate(infra *ir.Infrastructure, workloads *ir.Workloads, blueprint *ir.Blueprint) (*Report, error) {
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
	return evaluatePrepared(nodes, pods, groups, blueprint)
}

func evaluatePrepared(
	nodes []EffectiveNode,
	pods []UnrolledPod,
	groups []ResolvedGroup,
	blueprint *ir.Blueprint,
) (*Report, error) {
	nodeMap := indexNodesByName(nodes)
	podMap := indexPodsByID(pods)
	nodeLoads := initNodeLoads(nodes)

	selectorViolations, unassigned := accumulateLoads(blueprint.Solution, podMap, nodeMap, nodeLoads)
	overflow := computeCapacityOverflow(nodes, nodeLoads)
	gpuViolations, err := DeviceViolations(nodes, pods, blueprint.Solution)
	if err != nil {
		return nil, err
	}
	inOrder, err := checkAdmissionInOrder(blueprint, nodes, pods)
	if err != nil {
		return nil, err
	}
	spreads, err := EvaluateTopologySpread(nodes, pods, blueprint.Solution)
	if err != nil {
		return nil, err
	}
	placedGPU, capGPU := GPUAllocation(nodes, pods, blueprint.Solution)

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
		PlacementProblems:   PlacementProblems(pods, blueprint.Solution, blueprint.Unplaced),
		GangViolations:      VerifyGangs(groups, nodes, blueprint.Solution, blueprint.Metadata.Admission),
		AdmissionMode:       blueprint.Metadata.Admission,
		GPUPlaced:           placedGPU,
		GPUCapacity:         capGPU,
		InOrderViolations:   inOrder,
		Nodes:               nodes,
		NodeLoads:           nodeLoads,
	}, nil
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
) (int, int) {
	selectorViolations := 0
	unassigned := 0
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
		addPodToNode(nodeLoads[nodeName], pod)
		if !labelsMatchSelector(node.Labels, pod.NodeSelector) {
			selectorViolations++
		}
	}
	return selectorViolations, unassigned
}

func addPodToNode(load *NodeLoad, pod UnrolledPod) {
	load.Pods = append(load.Pods, pod.Identity)
	for d := ir.Dimension(0); d < ir.DimCount; d++ {
		load.Used[d] += pod.Requests[d]
	}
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
