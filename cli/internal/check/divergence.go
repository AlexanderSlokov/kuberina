package check

import (
	"sort"

	"github.com/AlexanderSlokov/kuberina/cli/internal/ir"
)

// NodeDivergence holds declared requests against steady-state usage for one node.
type NodeDivergence struct {
	NodeName     string
	UsagePods    int
	ExceededPods int
	RequestCPU   float64
	UsageCPU     float64
	DeltaCPU     float64
	DeltaCPUPct  float64
	RequestRAM   float64
	UsageRAM     float64
	PeakRAM      float64
	DeltaRAM     float64
	DeltaRAMPct  float64
	HasData      bool
}

// ClusterDivergence holds cluster totals for declared requests against steady-state usage.
type ClusterDivergence struct {
	RequestCPU  float64
	UsageCPU    float64
	DeltaCPU    float64
	DeltaCPUPct float64
	RequestRAM  float64
	UsageRAM    float64
	DeltaRAM    float64
	DeltaRAMPct float64
}

// HasAnyUsage reports whether at least one Pod declares at least one usage percentile.
//
// Example:
//
//	if check.HasAnyUsage(pods) { /* include divergence metrics */ }
func HasAnyUsage(pods []UnrolledPod) bool {
	for _, pod := range pods {
		if hasUsagePercentile(pod.Usage) {
			return true
		}
	}
	return false
}

func hasUsagePercentile(u *ir.Usage) bool {
	if u == nil {
		return false
	}
	return u.P50 != nil || u.P95 != nil || u.P99 != nil || u.Peak != nil
}

// SelectUsageVector selects the representative steady-state usage vector from u.
//
// Example:
//
//	vec, ok := check.SelectUsageVector(pod.Usage)
func SelectUsageVector(u *ir.Usage) (ir.Vector8D, bool) {
	if u == nil {
		return ir.Vector8D{}, false
	}
	// Prefer p95 as steady-state usage, falling back through p99, p50, and peak.
	for _, candidate := range []*ir.Resources{u.P95, u.P99, u.P50, u.Peak} {
		if candidate != nil {
			return candidate.DemandVector(), true
		}
	}
	return ir.Vector8D{}, false
}

// ComputeDivergence calculates cluster and per-node divergence between declared
// requests and steady-state usage across placed Pods that declare usage.
//
// Example:
//
//	hasUsage, clusterDiv, nodeDiv := check.ComputeDivergence(nodes, pods, bp.Solution)
func ComputeDivergence(
	nodes []EffectiveNode,
	pods []UnrolledPod,
	solution map[string]string,
) (bool, ClusterDivergence, map[string]NodeDivergence) {
	if !HasAnyUsage(pods) {
		return false, ClusterDivergence{}, map[string]NodeDivergence{}
	}
	perNode := initNodeDivergence(nodes)
	accumulateNodeDivergence(solution, indexPodsByID(pods), indexNodesByName(nodes), perNode)
	cluster := finalizeDivergenceTotals(nodes, perNode)
	return true, cluster, perNode
}

func initNodeDivergence(nodes []EffectiveNode) map[string]NodeDivergence {
	perNode := make(map[string]NodeDivergence, len(nodes))
	for _, node := range nodes {
		perNode[node.Name] = NodeDivergence{NodeName: node.Name}
	}
	return perNode
}

func accumulateNodeDivergence(
	solution map[string]string,
	podMap map[string]UnrolledPod,
	nodeMap map[string]EffectiveNode,
	perNode map[string]NodeDivergence,
) {
	podIDs := mapKeys(solution)
	sort.Strings(podIDs)
	for _, podID := range podIDs {
		addPodDivergence(podMap, nodeMap, perNode, podID, solution[podID])
	}
}

func addPodDivergence(
	podMap map[string]UnrolledPod,
	nodeMap map[string]EffectiveNode,
	perNode map[string]NodeDivergence,
	podID, nodeName string,
) {
	pod, podOK := podMap[podID]
	_, nodeOK := nodeMap[nodeName]
	if !podOK || !nodeOK {
		return
	}
	usageVec, ok := SelectUsageVector(pod.Usage)
	if !ok {
		return
	}
	entry := perNode[nodeName]
	addPodUsageEntry(&entry, pod, usageVec)
	perNode[nodeName] = entry
}

func addPodUsageEntry(entry *NodeDivergence, pod UnrolledPod, usageVec ir.Vector8D) {
	entry.HasData = true
	entry.UsagePods++
	if pod.Usage.ExceededRequestFraction > 0 {
		entry.ExceededPods++
	}
	entry.RequestCPU += pod.Requests[ir.DimCPU]
	entry.UsageCPU += usageVec[ir.DimCPU]
	entry.RequestRAM += pod.Requests[ir.DimRAM]
	entry.UsageRAM += usageVec[ir.DimRAM]
	if pod.Usage.Peak != nil {
		entry.PeakRAM += pod.Usage.Peak.RAM
	}
}

func finalizeDivergenceTotals(nodes []EffectiveNode, perNode map[string]NodeDivergence) ClusterDivergence {
	var cluster ClusterDivergence
	for _, node := range nodes {
		entry := perNode[node.Name]
		if !entry.HasData {
			continue
		}
		finalizeNodeDivergence(&entry)
		perNode[node.Name] = entry
		accumulateClusterDivergence(&cluster, entry)
	}
	cluster.DeltaCPU = cluster.UsageCPU - cluster.RequestCPU
	cluster.DeltaCPUPct = divergencePct(cluster.RequestCPU, cluster.UsageCPU)
	cluster.DeltaRAM = cluster.UsageRAM - cluster.RequestRAM
	cluster.DeltaRAMPct = divergencePct(cluster.RequestRAM, cluster.UsageRAM)
	return cluster
}

func finalizeNodeDivergence(entry *NodeDivergence) {
	entry.DeltaCPU = entry.UsageCPU - entry.RequestCPU
	entry.DeltaCPUPct = divergencePct(entry.RequestCPU, entry.UsageCPU)
	entry.DeltaRAM = entry.UsageRAM - entry.RequestRAM
	entry.DeltaRAMPct = divergencePct(entry.RequestRAM, entry.UsageRAM)
}

func accumulateClusterDivergence(cluster *ClusterDivergence, entry NodeDivergence) {
	cluster.RequestCPU += entry.RequestCPU
	cluster.UsageCPU += entry.UsageCPU
	cluster.RequestRAM += entry.RequestRAM
	cluster.UsageRAM += entry.UsageRAM
}

func divergencePct(request, usage float64) float64 {
	if request <= 0 {
		return 0
	}
	return (usage - request) / request * 100.0
}
