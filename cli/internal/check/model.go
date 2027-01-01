// Package check independently verifies a Kuberina IR v1 Blueprint against its
// Infrastructure and Workloads inputs and optionally renders an HTML heatmap.
//
// This package shares zero optimization code with kuberina-engine (Rust).
package check

import "github.com/AlexanderSlokov/kuberina/cli/internal/ir"

const floatTolerance = 1e-9

// EffectiveNode holds one node after Phase 0 DaemonSet capacity subtraction.
type EffectiveNode struct {
	Name       string
	Zone       string
	Rack       string
	Labels     map[string]string
	Capacity   ir.Vector8D
	GPUDevices int
}

// CheckOptions configures optional constraint verification behavior.
type CheckOptions struct {
	PackMemoryBy string
}

// UnrolledPod holds one replica of a workload declaration with resolved targets.
type UnrolledPod struct {
	Identity       string
	Declaration    string
	Requests       ir.Vector8D
	LimitsRAM      float64
	HasLimitsRAM   bool
	Usage          *ir.Usage
	GPUDevices     int
	GPUMilli       int
	HasGPUMilli    bool
	Arrival        *int
	NodeSelector   map[string]string
	Affinity       [][]string
	AntiAffinity   []string
	TopologySpread *ir.TopologySpread
	Gang           string
}

// TopologySpreadGroup holds the evaluated skew and soft penalty for one spread group.
type TopologySpreadGroup struct {
	Declaration string
	TopologyKey string
	ActualSkew  int
	MaxSkew     int
	Penalty     int
}

// NodeLoad records the total resource consumption and Pods assigned to one node.
type NodeLoad struct {
	Used ir.Vector8D
	Pods []string
}

// InOrderViolation names an unplaced Pod that could take a later Pod's place.
type InOrderViolation struct {
	Unplaced string
	Later    string
}

// Report holds every hard and soft constraint result from checking one blueprint.
type Report struct {
	TotalNodes          int
	ActiveNodes         int
	PlacedPods          int
	UnplacedPods        int
	SelectorViolations  int
	CapacityOverflow    ir.Vector8D
	GPUDeviceViolations []string
	UnassignedPods      int
	AffinityViolations  int
	TopologySpreads     []TopologySpreadGroup
	PlacementProblems   []string
	GangViolations      []string
	AdmissionMode       string
	PackMemoryBy        string
	MemoryLimits        map[string]ir.NodeMemoryLimits
	OvercommittedNodes  []string
	MemoryWarnings      []string
	GPUPlaced           float64
	GPUCapacity         float64
	InOrderViolations   []InOrderViolation
	Nodes               []EffectiveNode
	NodeLoads           map[string]*NodeLoad
	HasUsage            bool
	ClusterDivergence   ClusterDivergence
	NodeDivergence      map[string]NodeDivergence
}

// HasHardViolations reports whether any hard constraint or admission rule failed.
//
// Example:
//
//	if report.HasHardViolations() { /* reject blueprint */ }
func (r *Report) HasHardViolations() bool {
	if r.SelectorViolations > 0 || r.UnassignedPods > 0 {
		return true
	}
	if len(r.GPUDeviceViolations) > 0 || len(r.PlacementProblems) > 0 || len(r.InOrderViolations) > 0 || len(r.GangViolations) > 0 {
		return true
	}
	for d := ir.Dimension(0); d < ir.DimCount; d++ {
		if r.CapacityOverflow[d] > floatTolerance {
			return true
		}
	}
	return false
}
