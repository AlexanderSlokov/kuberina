package check

import (
	"fmt"
	"math"
	"sort"

	"github.com/AlexanderSlokov/kuberina/cli/internal/ir"
)

// PreDeductDaemonSets subtracts matching DaemonSet resources from each node (Phase 0).
//
// Example:
//
//	netNodes := check.PreDeductDaemonSets(infra.Nodes, infra.DaemonSets)
func PreDeductDaemonSets(nodes []ir.Node, daemonsets []ir.DaemonSet) []EffectiveNode {
	effective := make([]EffectiveNode, 0, len(nodes))
	for _, node := range nodes {
		capVec := node.Allocatable.CapacityVector()
		subtractMatchingDaemonSets(&capVec, node.Labels, daemonsets)
		effective = append(effective, EffectiveNode{
			Name:       node.Name,
			Zone:       node.Zone,
			Rack:       node.Rack,
			Labels:     node.Labels,
			Capacity:   capVec,
			GPUDevices: node.GPUDevices,
		})
	}
	return effective
}

func subtractMatchingDaemonSets(capVec *ir.Vector8D, labels map[string]string, daemonsets []ir.DaemonSet) {
	for _, ds := range daemonsets {
		if !labelsMatchSelector(labels, ds.NodeSelector) {
			continue
		}
		demand := ds.Resources.DemandVector()
		for d := ir.Dimension(0); d < ir.DimCount; d++ {
			if !math.IsInf(capVec[d], 1) {
				capVec[d] -= demand[d]
			}
		}
	}
}

func labelsMatchSelector(labels, selector map[string]string) bool {
	for k, want := range selector {
		got, ok := labels[k]
		if !ok || got != want {
			return false
		}
	}
	return true
}

// ReplicaName formats one unrolled replica name per ir-v1.md §3.1.
//
// Example:
//
//	name := check.ReplicaName("worker", 3, 18) // "worker-0003"
func ReplicaName(name string, index, total int) string {
	if total <= 1 {
		return name + "-0"
	}
	return fmt.Sprintf("%s-%04d", name, index)
}

// UnrollWorkloads expands every workload declaration into per-replica Pods in
// sorted namespace order and document declaration order.
//
// Example:
//
//	pods, err := check.UnrollWorkloads(workloads)
func UnrollWorkloads(workloads *ir.Workloads) ([]UnrolledPod, error) {
	namespaces := sortedNamespaceKeys(workloads.Namespaces)
	var pods []UnrolledPod
	for _, ns := range namespaces {
		for _, decl := range workloads.Namespaces[ns] {
			expanded, err := expandDeclaration(ns, decl)
			if err != nil {
				return nil, err
			}
			pods = append(pods, expanded...)
		}
	}
	return pods, nil
}

func sortedNamespaceKeys(m map[string][]ir.Pod) []string {
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}

func expandDeclaration(ns string, decl ir.Pod) ([]UnrolledPod, error) {
	total := decl.Replicas
	if total < 1 {
		total = 1
	}
	declarationID := ns + "/" + decl.Name
	req := decl.Requests.DemandVector()
	gpuDevices, hasMilli, err := applyGPUMilli(declarationID, decl.GPUMilli, &req)
	if err != nil {
		return nil, err
	}
	limitsRAM, hasLimitsRAM := extractLimitsRAM(decl.Limits)
	out := make([]UnrolledPod, 0, total)
	for i := 0; i < total; i++ {
		out = append(out, UnrolledPod{
			Identity:       ns + "/" + ReplicaName(decl.Name, i, total),
			Declaration:    declarationID,
			Requests:       req,
			LimitsRAM:      limitsRAM,
			HasLimitsRAM:   hasLimitsRAM,
			Usage:          decl.Usage,
			GPUDevices:     gpuDevices,
			GPUMilli:       decl.GPUMilli,
			HasGPUMilli:    hasMilli,
			Arrival:        decl.Arrival,
			NodeSelector:   decl.NodeSelector,
			Affinity:       wrapRawTargets(decl.Affinity),
			AntiAffinity:   append([]string(nil), decl.AntiAffinity...),
			TopologySpread: decl.TopologySpread,
			Gang:           decl.Gang,
		})
	}
	return out, nil
}

func extractLimitsRAM(limits *ir.Limits) (float64, bool) {
	if limits == nil || !limits.HasRAM {
		return 0, false
	}
	return limits.RAM, true
}

func wrapRawTargets(raw []string) [][]string {
	out := make([][]string, len(raw))
	for i, target := range raw {
		out[i] = []string{target}
	}
	return out
}

func applyGPUMilli(declaration string, gpuMilli int, req *ir.Vector8D) (int, bool, error) {
	if gpuMilli == 0 {
		return 0, false, nil
	}
	if gpuMilli < 1 || gpuMilli > milliPerDevice {
		return 0, false, fmt.Errorf("%s has gpuMilli %d; expected integer in 1..=1000", declaration, gpuMilli)
	}
	devices := req[ir.DimGPU]
	if devices < 1 || devices != math.Trunc(devices) {
		return 0, false, fmt.Errorf(
			"%s has gpuMilli %d with requests.gpu %g; expected a whole number >= 1",
			declaration, gpuMilli, devices)
	}
	req[ir.DimGPU] = devices * float64(gpuMilli) / float64(milliPerDevice)
	return int(devices), true, nil
}

// ResolveTargets replaces declaration and Pod target strings with concrete
// Pod identities per ir-v1.md §3.1.1.
//
// Example:
//
//	err := check.ResolveTargets(pods)
func ResolveTargets(pods []UnrolledPod) error {
	replicasOf, identities := indexPodTargets(pods)
	for i := range pods {
		if err := resolvePodTargets(&pods[i], replicasOf, identities); err != nil {
			return err
		}
	}
	return nil
}

func indexPodTargets(pods []UnrolledPod) (map[string][]string, map[string]struct{}) {
	replicasOf := make(map[string][]string)
	identities := make(map[string]struct{}, len(pods))
	for _, pod := range pods {
		replicasOf[pod.Declaration] = append(replicasOf[pod.Declaration], pod.Identity)
		identities[pod.Identity] = struct{}{}
	}
	return replicasOf, identities
}

func resolvePodTargets(
	pod *UnrolledPod,
	replicasOf map[string][]string,
	identities map[string]struct{},
) error {
	resolvedAffinity := make([][]string, 0, len(pod.Affinity))
	for _, rawEntry := range pod.Affinity {
		others, err := namedOtherPods(rawEntry[0], pod.Identity, replicasOf, identities)
		if err != nil {
			return err
		}
		resolvedAffinity = append(resolvedAffinity, others)
	}
	pod.Affinity = resolvedAffinity

	var resolvedAnti []string
	for _, rawTarget := range pod.AntiAffinity {
		others, err := namedOtherPods(rawTarget, pod.Identity, replicasOf, identities)
		if err != nil {
			return err
		}
		resolvedAnti = append(resolvedAnti, others...)
	}
	pod.AntiAffinity = resolvedAnti
	return nil
}

func namedOtherPods(
	target, self string,
	replicasOf map[string][]string,
	identities map[string]struct{},
) ([]string, error) {
	named, err := lookupTarget(target, self, replicasOf, identities)
	if err != nil {
		return nil, err
	}
	others := make([]string, 0, len(named))
	for _, id := range named {
		if id != self {
			others = append(others, id)
		}
	}
	return others, nil
}

func lookupTarget(
	target, self string,
	replicasOf map[string][]string,
	identities map[string]struct{},
) ([]string, error) {
	if list, ok := replicasOf[target]; ok {
		return list, nil
	}
	if _, ok := identities[target]; ok {
		return []string{target}, nil
	}
	return nil, fmt.Errorf(
		"Pod %q has target %q, which matches no declaration and no Pod; expected namespace/name or namespace/name-NNNN",
		self, target)
}
