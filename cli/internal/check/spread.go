package check

import (
	"fmt"
	"strings"
)

type spreadGroupSpec struct {
	declaration string
	topologyKey string
	maxSkew     int
	podIDs      []string
}

// ResolveTopologyDomain returns the topology domain of node for topologyKey per ir-v1.md §3.1.2.
//
// Example:
//
//	zone := check.ResolveTopologyDomain(node, "topology.kubernetes.io/zone")
func ResolveTopologyDomain(node EffectiveNode, topologyKey string) string {
	switch topologyKey {
	case "":
		return ""
	case "zone", "topology.kubernetes.io/zone":
		return firstNonEmpty(node.Zone, node.Labels["topology.kubernetes.io/zone"])
	case "rack", "topology.kubernetes.io/rack", "kuberina.io/rack":
		return firstNonEmpty(node.Rack, node.Labels["topology.kubernetes.io/rack"], node.Labels["kuberina.io/rack"])
	case "kubernetes.io/hostname":
		return firstNonEmpty(node.Labels["kubernetes.io/hostname"], node.Name)
	default:
		return node.Labels[topologyKey]
	}
}

func firstNonEmpty(values ...string) string {
	for _, v := range values {
		if v != "" {
			return v
		}
	}
	return ""
}

// EvaluateTopologySpread computes actual skew and soft penalty for every
// topologySpread group against nodes and solution (ir-v1.md §3.1.2).
//
// Example:
//
//	spreads, err := check.EvaluateTopologySpread(nodes, pods, blueprint.Solution)
func EvaluateTopologySpread(
	nodes []EffectiveNode,
	pods []UnrolledPod,
	solution map[string]string,
) ([]TopologySpreadGroup, error) {
	specs, err := collectSpreadGroups(pods)
	if err != nil {
		return nil, err
	}
	if len(specs) == 0 {
		return nil, nil
	}
	nodeMap := indexNodesByName(nodes)
	results := make([]TopologySpreadGroup, 0, len(specs))
	for _, spec := range specs {
		results = append(results, scoreSpreadGroup(spec, nodes, nodeMap, solution))
	}
	return results, nil
}

func collectSpreadGroups(pods []UnrolledPod) ([]spreadGroupSpec, error) {
	indexByKey := make(map[string]int)
	var groups []spreadGroupSpec
	for _, pod := range pods {
		if pod.TopologySpread == nil {
			continue
		}
		var err error
		groups, err = appendPodToSpreadGroup(groups, indexByKey, pod)
		if err != nil {
			return nil, err
		}
	}
	return groups, nil
}

func appendPodToSpreadGroup(
	groups []spreadGroupSpec,
	indexByKey map[string]int,
	pod UnrolledPod,
) ([]spreadGroupSpec, error) {
	if pod.TopologySpread.TopologyKey == "" {
		return nil, fmt.Errorf(
			"Pod %q has empty topologySpread.topologyKey; expected a non-empty key",
			pod.Identity)
	}
	decl := spreadDeclarationName(pod)
	mapKey := decl + "\x00" + pod.TopologySpread.TopologyKey
	if idx, ok := indexByKey[mapKey]; ok {
		groups[idx].podIDs = append(groups[idx].podIDs, pod.Identity)
		return groups, nil
	}
	indexByKey[mapKey] = len(groups)
	return append(groups, spreadGroupSpec{
		declaration: decl,
		topologyKey: pod.TopologySpread.TopologyKey,
		maxSkew:     pod.TopologySpread.MaxSkew,
		podIDs:      []string{pod.Identity},
	}), nil
}

func spreadDeclarationName(pod UnrolledPod) string {
	if pod.Declaration != "" {
		return pod.Declaration
	}
	if idx := strings.LastIndex(pod.Identity, "-"); idx > 0 {
		return pod.Identity[:idx]
	}
	return pod.Identity
}

func scoreSpreadGroup(
	spec spreadGroupSpec,
	nodes []EffectiveNode,
	nodeMap map[string]EffectiveNode,
	solution map[string]string,
) TopologySpreadGroup {
	counts := initDomainCounts(nodes, spec.topologyKey)
	countPlacedDomains(counts, spec.podIDs, spec.topologyKey, nodeMap, solution)
	skew := domainSkew(counts)
	penalty := skew - spec.maxSkew
	if penalty < 0 {
		penalty = 0
	}
	return TopologySpreadGroup{
		Declaration: spec.declaration,
		TopologyKey: spec.topologyKey,
		ActualSkew:  skew,
		MaxSkew:     spec.maxSkew,
		Penalty:     penalty,
	}
}

func initDomainCounts(nodes []EffectiveNode, topologyKey string) map[string]int {
	counts := make(map[string]int)
	for _, node := range nodes {
		domain := ResolveTopologyDomain(node, topologyKey)
		if domain != "" {
			counts[domain] = 0
		}
	}
	return counts
}

func countPlacedDomains(
	counts map[string]int,
	podIDs []string,
	topologyKey string,
	nodeMap map[string]EffectiveNode,
	solution map[string]string,
) {
	for _, id := range podIDs {
		nodeName, placed := solution[id]
		if !placed {
			continue
		}
		node, exists := nodeMap[nodeName]
		if !exists {
			continue
		}
		domain := ResolveTopologyDomain(node, topologyKey)
		if domain != "" {
			counts[domain]++
		}
	}
}

func domainSkew(counts map[string]int) int {
	if len(counts) < 2 {
		return 0
	}
	first := true
	minCount, maxCount := 0, 0
	for _, count := range counts {
		if first {
			minCount, maxCount, first = count, count, false
			continue
		}
		minCount = min(minCount, count)
		maxCount = max(maxCount, count)
	}
	return maxCount - minCount
}
