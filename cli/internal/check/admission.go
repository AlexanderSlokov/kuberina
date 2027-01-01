package check

import (
	"fmt"
	"math"
	"sort"

	"github.com/AlexanderSlokov/kuberina/cli/internal/ir"
)

// PlacementProblems reports Pods missing from both lists, Pods in both lists,
// and identities that do not belong to the workloads document.
//
// Example:
//
//	problems := check.PlacementProblems(pods, bp.Solution, bp.Unplaced)
func PlacementProblems(pods []UnrolledPod, solution map[string]string, unplaced []string) []string {
	declined := toStringSet(unplaced)
	known := make(map[string]struct{}, len(pods))
	var problems []string
	for _, pod := range pods {
		id := pod.Identity
		known[id] = struct{}{}
		_, inSol := solution[id]
		_, inUnp := declined[id]
		if inSol && inUnp {
			problems = append(problems, fmt.Sprintf("%s is in both solution and unplaced", id))
		} else if !inSol && !inUnp {
			problems = append(problems, fmt.Sprintf("%s is in neither solution nor unplaced", id))
		}
	}
	return append(problems, strangerProblems(known, solution, unplaced)...)
}

func strangerProblems(known map[string]struct{}, solution map[string]string, unplaced []string) []string {
	seen := make(map[string]struct{})
	var strangers []string
	solKeys := mapKeys(solution)
	sort.Strings(solKeys)
	for _, id := range append(solKeys, unplaced...) {
		if _, ok := known[id]; ok {
			continue
		}
		if _, dup := seen[id]; dup {
			continue
		}
		seen[id] = struct{}{}
		strangers = append(strangers, fmt.Sprintf("%s is not a Pod of the workloads", id))
	}
	return strangers
}

// ArrivalRanks maps each Pod identity to its 0-based position in arrival order (ir-v1.md §3.5).
//
// Example:
//
//	ranks, err := check.ArrivalRanks(pods)
func ArrivalRanks(pods []UnrolledPod) (map[string]int, error) {
	indices, err := collectArrivalIndices(pods)
	if err != nil {
		return nil, err
	}
	sort.Slice(indices, func(a, b int) bool {
		ia, ib := indices[a], indices[b]
		if *pods[ia].Arrival != *pods[ib].Arrival {
			return *pods[ia].Arrival < *pods[ib].Arrival
		}
		return ia < ib
	})
	ranks := make(map[string]int, len(pods))
	for rank, idx := range indices {
		ranks[pods[idx].Identity] = rank
	}
	return ranks, nil
}

func collectArrivalIndices(pods []UnrolledPod) ([]int, error) {
	indices := make([]int, len(pods))
	for i, pod := range pods {
		if pod.Arrival == nil {
			return nil, fmt.Errorf("Pod %q has no arrival; in-order admission requires arrival on every declaration", pod.Identity)
		}
		indices[i] = i
	}
	return indices, nil
}

// GPUAllocation returns placed GPU demand and finite cluster GPU capacity in devices.
//
// Example:
//
//	placed, capacity := check.GPUAllocation(nodes, pods, bp.Solution)
func GPUAllocation(nodes []EffectiveNode, pods []UnrolledPod, solution map[string]string) (float64, float64) {
	placed := 0.0
	for _, pod := range pods {
		if _, ok := solution[pod.Identity]; ok {
			placed += pod.Requests[ir.DimGPU]
		}
	}
	capacity := 0.0
	for _, node := range nodes {
		gpu := node.Capacity[ir.DimGPU]
		if !math.IsInf(gpu, 1) {
			capacity += gpu
		}
	}
	return placed, capacity
}

type admissionContext struct {
	ranks    map[string]int
	podMap   map[string]UnrolledPod
	nodeMap  map[string]EffectiveNode
	loads    map[string]ir.Vector8D
	solution map[string]string
	packMode string
}

// InOrderViolations returns (unplaced, later) pairs where the unplaced Pod could
// take the place of a placed Pod that arrived after it (ir-v1.md §4.1).
//
// Example:
//
//	violations, err := check.InOrderViolations(nodes, pods, bp.Solution, bp.Unplaced)
func InOrderViolations(
	nodes []EffectiveNode, pods []UnrolledPod, solution map[string]string, unplaced []string,
) ([]InOrderViolation, error) {
	return InOrderViolationsForMode(nodes, pods, solution, unplaced, PackMemoryRequest)
}

// InOrderViolationsForMode returns (unplaced, later) pairs where the unplaced Pod could
// take the place of a placed Pod that arrived after it under packMode (ir-v1.md §4.1).
//
// Example:
//
//	violations, err := check.InOrderViolationsForMode(nodes, pods, bp.Solution, bp.Unplaced, check.PackMemoryLimit)
func InOrderViolationsForMode(
	nodes []EffectiveNode, pods []UnrolledPod, solution map[string]string, unplaced []string, packMode string,
) ([]InOrderViolation, error) {
	ranks, err := ArrivalRanks(pods)
	if err != nil {
		return nil, err
	}
	podMap := indexPodsByID(pods)
	ctx := admissionContext{
		ranks: ranks, podMap: podMap, nodeMap: indexNodesByName(nodes),
		loads: computeSolutionLoads(podMap, solution, packMode), solution: solution, packMode: packMode,
	}
	return collectInOrderViolations(ctx, sortedByRank(unplaced, ranks), sortedByRank(mapKeys(solution), ranks))
}

func collectInOrderViolations(
	ctx admissionContext, unplacedOrdered, placedOrdered []string,
) ([]InOrderViolation, error) {
	var violations []InOrderViolation
	for _, early := range unplacedOrdered {
		later, found, err := firstReplaceableLater(early, placedOrdered, ctx)
		if err != nil {
			return nil, err
		}
		if found {
			violations = append(violations, InOrderViolation{Unplaced: early, Later: later})
		}
	}
	return violations, nil
}

func firstReplaceableLater(early string, placedOrdered []string, ctx admissionContext) (string, bool, error) {
	earlyRank := ctx.ranks[early]
	for _, later := range placedOrdered {
		if ctx.ranks[later] <= earlyRank {
			continue
		}
		node := ctx.nodeMap[ctx.solution[later]]
		ok, err := couldTakePlace(ctx.podMap[early], ctx.podMap[later], node, ctx)
		if err != nil {
			return "", false, err
		}
		if ok {
			return later, true, nil
		}
	}
	return "", false, nil
}

func couldTakePlace(incoming, leaving UnrolledPod, node EffectiveNode, ctx admissionContext) (bool, error) {
	if !labelsMatchSelector(node.Labels, incoming.NodeSelector) {
		return false, nil
	}
	if !fitsSwapResources(incoming, leaving, node, ctx.loads[node.Name], ctx.packMode) {
		return false, nil
	}
	if node.GPUDevices == 0 {
		return true, nil
	}
	shapes, err := shapesAfterSwap(node.Name, incoming, leaving.Identity, ctx.podMap, ctx.solution)
	if err != nil {
		return false, err
	}
	return FitsOnDevices(node.GPUDevices, shapes), nil
}

func fitsSwapResources(
	incoming, leaving UnrolledPod, node EffectiveNode, nodeLoad ir.Vector8D, packMode string,
) bool {
	inReq := effectiveRequests(incoming, packMode)
	outReq := effectiveRequests(leaving, packMode)
	for d := ir.Dimension(0); d < ir.DimCount; d++ {
		if nodeLoad[d]-outReq[d]+inReq[d] > node.Capacity[d]+floatTolerance {
			return false
		}
	}
	return true
}

func effectiveRequests(pod UnrolledPod, packMode string) ir.Vector8D {
	req := pod.Requests
	// Ignore fallback warnings here because accumulateLoads emits them once per Pod.
	req[ir.DimRAM], _ = PackedRAM(pod, packMode)
	return req
}

func shapesAfterSwap(
	nodeName string, incoming UnrolledPod, leavingID string, podMap map[string]UnrolledPod, solution map[string]string,
) ([]DeviceShape, error) {
	shapes, err := collectNodeDeviceShapes(nodeName, leavingID, podMap, solution)
	if err != nil {
		return nil, err
	}
	shape, usesGPU, err := PodDeviceShape(incoming)
	if err != nil {
		return nil, err
	}
	if usesGPU {
		shapes = append(shapes, shape)
	}
	return shapes, nil
}

func collectNodeDeviceShapes(
	nodeName, leavingID string, podMap map[string]UnrolledPod, solution map[string]string,
) ([]DeviceShape, error) {
	var shapes []DeviceShape
	for id, assigned := range solution {
		if assigned != nodeName || id == leavingID {
			continue
		}
		shape, usesGPU, err := PodDeviceShape(podMap[id])
		if err != nil {
			return nil, err
		}
		if usesGPU {
			shapes = append(shapes, shape)
		}
	}
	return shapes, nil
}

func computeSolutionLoads(
	podMap map[string]UnrolledPod, solution map[string]string, packMode string,
) map[string]ir.Vector8D {
	loads := make(map[string]ir.Vector8D)
	for id, nodeName := range solution {
		vec := loads[nodeName]
		req := effectiveRequests(podMap[id], packMode)
		for d := ir.Dimension(0); d < ir.DimCount; d++ {
			vec[d] += req[d]
		}
		loads[nodeName] = vec
	}
	return loads
}

func sortedByRank(ids []string, ranks map[string]int) []string {
	out := append([]string(nil), ids...)
	sort.Slice(out, func(i, j int) bool { return ranks[out[i]] < ranks[out[j]] })
	return out
}

func toStringSet(items []string) map[string]struct{} {
	set := make(map[string]struct{}, len(items))
	for _, s := range items {
		set[s] = struct{}{}
	}
	return set
}

func mapKeys(m map[string]string) []string {
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	return keys
}
