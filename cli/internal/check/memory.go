package check

import (
	"fmt"
	"math"
	"sort"

	"github.com/AlexanderSlokov/kuberina/cli/internal/ir"
)

const (
	// PackMemoryRequest packs Pod memory using requests.ram.
	PackMemoryRequest = "request"
	// PackMemoryUsageP99 packs Pod memory using max(requests.ram, usage.p99.ram).
	PackMemoryUsageP99 = "usage-p99"
	// PackMemoryUsagePeak packs Pod memory using max(requests.ram, usage.peak.ram).
	PackMemoryUsagePeak = "usage-peak"
	// PackMemoryLimit packs Pod memory using max(requests.ram, limits.ram).
	PackMemoryLimit = "limit"

	memoryLimitsTolerance = 1e-6
)

// ValidatePackMemoryBy verifies that mode is one of the supported memory packing modes.
//
// Example:
//
//	if err := check.ValidatePackMemoryBy("usage-p99"); err != nil { /* reject flag */ }
func ValidatePackMemoryBy(mode string) error {
	switch mode {
	case PackMemoryRequest, PackMemoryUsageP99, PackMemoryUsagePeak, PackMemoryLimit:
		return nil
	default:
		return fmt.Errorf(
			"memory packing mode %q is not valid; expected request, usage-p99, usage-peak, or limit",
			mode,
		)
	}
}

// ResolvePackMemoryBy returns the active memory packing mode from flag or blueprint metadata.
//
// Example:
//
//	mode, err := check.ResolvePackMemoryBy("", bp.Metadata.PackMemoryBy)
func ResolvePackMemoryBy(flagMode, blueprintMode string) (string, error) {
	if flagMode != "" {
		if err := ValidatePackMemoryBy(flagMode); err != nil {
			return "", err
		}
		return flagMode, nil
	}
	if blueprintMode != "" {
		if err := ValidatePackMemoryBy(blueprintMode); err != nil {
			return "", err
		}
		return blueprintMode, nil
	}
	return PackMemoryRequest, nil
}

// PackedRAM returns the RAM demand used for packing pod under mode and an optional warning.
//
// Example:
//
//	ram, warning := check.PackedRAM(pod, check.PackMemoryLimit)
func PackedRAM(pod UnrolledPod, mode string) (float64, string) {
	reqRAM := pod.Requests[ir.DimRAM]
	switch mode {
	case PackMemoryUsageP99:
		return packedUsageP99RAM(pod, reqRAM), ""
	case PackMemoryUsagePeak:
		return packedUsagePeakRAM(pod, reqRAM), ""
	case PackMemoryLimit:
		return packedLimitRAM(pod, reqRAM)
	default:
		return reqRAM, ""
	}
}

func packedUsageP99RAM(pod UnrolledPod, reqRAM float64) float64 {
	if pod.Usage == nil || pod.Usage.P99 == nil {
		return reqRAM
	}
	return math.Max(reqRAM, pod.Usage.P99.RAM)
}

func packedUsagePeakRAM(pod UnrolledPod, reqRAM float64) float64 {
	if pod.Usage == nil || pod.Usage.Peak == nil {
		return reqRAM
	}
	return math.Max(reqRAM, pod.Usage.Peak.RAM)
}

func packedLimitRAM(pod UnrolledPod, reqRAM float64) (float64, string) {
	if !pod.HasLimitsRAM {
		return reqRAM, fmt.Sprintf(
			"Warning: Pod %s has no limits.ram; using requests.ram for --pack-memory-by limit",
			pod.Identity,
		)
	}
	return math.Max(reqRAM, pod.LimitsRAM), ""
}

// EvaluateMemoryLimits computes per-node Pod memory limit sums and checks blueprint.MemoryLimits.
//
// Example:
//
//	limits, overcommitted, problems := check.EvaluateMemoryLimits(nodes, pods, bp.Solution, bp.MemoryLimits)
func EvaluateMemoryLimits(
	nodes []EffectiveNode,
	pods []UnrolledPod,
	solution map[string]string,
	bpLimits map[string]ir.NodeMemoryLimits,
) (map[string]ir.NodeMemoryLimits, []string, []string) {
	limitSums, active := sumNodeMemoryLimits(nodes, pods, solution)
	computed, overcommitted := buildComputedMemoryLimits(nodes, active, limitSums)
	problems := verifyBlueprintMemoryLimits(nodes, computed, bpLimits)
	return computed, overcommitted, problems
}

func sumNodeMemoryLimits(
	nodes []EffectiveNode, pods []UnrolledPod, solution map[string]string,
) (map[string]float64, map[string]bool) {
	nodeMap := indexNodesByName(nodes)
	podMap := indexPodsByID(pods)
	limitSums := make(map[string]float64)
	active := make(map[string]bool)
	for podID, nodeName := range solution {
		pod, podOK := podMap[podID]
		_, nodeOK := nodeMap[nodeName]
		if !podOK || !nodeOK {
			continue
		}
		active[nodeName] = true
		if pod.HasLimitsRAM {
			limitSums[nodeName] += pod.LimitsRAM
		}
	}
	return limitSums, active
}

func buildComputedMemoryLimits(
	nodes []EffectiveNode,
	active map[string]bool,
	limitSums map[string]float64,
) (map[string]ir.NodeMemoryLimits, []string) {
	computed := make(map[string]ir.NodeMemoryLimits)
	var overcommitted []string
	for _, node := range nodes {
		if !active[node.Name] {
			continue
		}
		entry := nodeMemoryLimitEntry(node, limitSums[node.Name])
		computed[node.Name] = entry
		if entry.Overcommitted {
			overcommitted = append(overcommitted, node.Name)
		}
	}
	sort.Strings(overcommitted)
	return computed, overcommitted
}

func nodeMemoryLimitEntry(node EffectiveNode, limits float64) ir.NodeMemoryLimits {
	capRAM := node.Capacity[ir.DimRAM]
	if math.IsInf(capRAM, 1) {
		return ir.NodeMemoryLimits{Limits: limits, Allocatable: 0, Overcommitted: false}
	}
	return ir.NodeMemoryLimits{
		Limits:        limits,
		Allocatable:   capRAM,
		Overcommitted: limits > capRAM+floatTolerance,
	}
}

func verifyBlueprintMemoryLimits(
	nodes []EffectiveNode, computed, bpLimits map[string]ir.NodeMemoryLimits,
) []string {
	if len(bpLimits) == 0 {
		return nil
	}
	nodeMap := indexNodesByName(nodes)
	var problems []string
	for _, name := range sortedLimitKeys(computed) {
		unconstrained := math.IsInf(nodeMap[name].Capacity[ir.DimRAM], 1)
		problems = append(problems, compareNodeMemoryLimit(name, computed[name], bpLimits, unconstrained)...)
	}
	return append(problems, unknownLimitNodeProblems(computed, bpLimits)...)
}

func unknownLimitNodeProblems(computed, bpLimits map[string]ir.NodeMemoryLimits) []string {
	var problems []string
	for _, name := range sortedLimitKeys(bpLimits) {
		if _, ok := computed[name]; !ok {
			problems = append(problems, fmt.Sprintf("memoryLimits contains inactive or unknown node %s", name))
		}
	}
	return problems
}

func compareNodeMemoryLimit(
	name string, want ir.NodeMemoryLimits, bpLimits map[string]ir.NodeMemoryLimits, ramUnconstrained bool,
) []string {
	got, ok := bpLimits[name]
	if !ok {
		return []string{fmt.Sprintf("memoryLimits is missing active node %s", name)}
	}
	return collectMemoryLimitDiffs(name, got, want, ramUnconstrained)
}

func collectMemoryLimitDiffs(
	name string, got, want ir.NodeMemoryLimits, ramUnconstrained bool,
) []string {
	var problems []string
	if math.Abs(got.Limits-want.Limits) > memoryLimitsTolerance {
		problems = append(problems, fmt.Sprintf("memoryLimits[%s].limits is %g; expected %g", name, got.Limits, want.Limits))
	}
	if !ramUnconstrained && math.Abs(got.Allocatable-want.Allocatable) > memoryLimitsTolerance {
		problems = append(problems, fmt.Sprintf("memoryLimits[%s].allocatable is %g; expected %g", name, got.Allocatable, want.Allocatable))
	}
	if got.Overcommitted != want.Overcommitted {
		problems = append(problems, fmt.Sprintf("memoryLimits[%s].overcommitted is %t; expected %t", name, got.Overcommitted, want.Overcommitted))
	}
	return problems
}

func sortedLimitKeys(m map[string]ir.NodeMemoryLimits) []string {
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}
