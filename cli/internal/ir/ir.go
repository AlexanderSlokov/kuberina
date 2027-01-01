// Package ir holds the Kuberina IR v1 document types.
//
// The complete schema is docs/references/ir-v1.md. These structs are the Go types;
// engine/src/parser.rs holds the Rust types. Every field here must match the specification.
package ir

import (
	"fmt"
	"math"

	"github.com/AlexanderSlokov/kuberina/cli/internal/quantity"
	"gopkg.in/yaml.v3"
)

const (
	// APIVersion every document Kuberina writes carries.
	APIVersion = "kuberina.io/v1"

	KindInfrastructure = "Infrastructure"
	KindWorkloads      = "Workloads"
	KindBlueprint      = "Blueprint"
)

// Dimension identifies one of the eight Kuberina IR v1 resource dimensions.
type Dimension uint8

const (
	DimCPU Dimension = iota
	DimRAM
	DimGPU
	DimStorage
	DimDiskRead
	DimDiskWrite
	DimNetIn
	DimNetOut
	DimCount
)

// DimensionNames maps each Dimension to its display name in ASD-STE100 reports.
var DimensionNames = [DimCount]string{
	DimCPU:       "CPU",
	DimRAM:       "RAM",
	DimGPU:       "GPU",
	DimStorage:   "Storage",
	DimDiskRead:  "Disk Read",
	DimDiskWrite: "Disk Write",
	DimNetIn:     "Net In",
	DimNetOut:    "Net Out",
}

// DimensionMask records which dimensions were explicitly present in a YAML resource block.
type DimensionMask uint8

// Vector8D holds one numeric value for each of the eight resource dimensions.
type Vector8D [DimCount]float64

// Resources is the eight-dimensional block used for capacity and for demand.
//
// Units are normative: CPU in cores, RAM and storage in GiB, GPU in whole devices,
// disk and network throughput in MB/s.
type Resources struct {
	CPU      float64    `yaml:"cpu,omitempty"`
	RAM      float64    `yaml:"ram,omitempty"`
	GPU      float64    `yaml:"gpu,omitempty"`
	Storage  float64    `yaml:"storage,omitempty"`
	Disk     *DiskIO    `yaml:"disk,omitempty"`
	Network  *NetworkIO `yaml:"network,omitempty"`
	declared DimensionMask
}

// Empty reports whether nothing was declared, so the caller can omit the block.
func (r Resources) Empty() bool {
	return r.CPU == 0 && r.RAM == 0 && r.GPU == 0 && r.Storage == 0 &&
		r.Disk == nil && r.Network == nil
}

// Has reports whether dim was explicitly declared when r was read from YAML.
//
// Example:
//
//	if node.Allocatable.Has(ir.DimGPU) { /* explicit value, possibly 0 */ }
func (r Resources) Has(dim Dimension) bool {
	return r.declared&(1<<dim) != 0
}

// MarkDeclared marks dim as explicitly present in r.
//
// Example:
//
//	r.MarkDeclared(ir.DimGPU)
func (r *Resources) MarkDeclared(dim Dimension) {
	r.declared |= 1 << dim
}

// DemandVector projects r onto an 8D vector where omitted dimensions default to 0.
//
// Example:
//
//	demand := pod.Requests.DemandVector()
func (r Resources) DemandVector() Vector8D {
	v := Vector8D{
		DimCPU:     r.CPU,
		DimRAM:     r.RAM,
		DimGPU:     r.GPU,
		DimStorage: r.Storage,
	}
	if r.Disk != nil {
		v[DimDiskRead] = r.Disk.Read
		v[DimDiskWrite] = r.Disk.Write
	}
	if r.Network != nil {
		v[DimNetIn] = r.Network.In
		v[DimNetOut] = r.Network.Out
	}
	return v
}

// CapacityVector projects r onto an 8D capacity vector per ir-v1.md §1.
// Explicitly declared dimensions keep their value (including 0.0); omitted
// dimensions become +Inf (unconstrained).
//
// Example:
//
//	capVec := node.Allocatable.CapacityVector()
func (r Resources) CapacityVector() Vector8D {
	demand := r.DemandVector()
	var capVec Vector8D
	for d := Dimension(0); d < DimCount; d++ {
		if r.Has(d) {
			capVec[d] = demand[d]
			continue
		}
		capVec[d] = math.Inf(1)
	}
	return capVec
}

type DiskIO struct {
	Read  float64 `yaml:"read,omitempty"`
	Write float64 `yaml:"write,omitempty"`
}

type NetworkIO struct {
	In  float64 `yaml:"in,omitempty"`
	Out float64 `yaml:"out,omitempty"`
}

// Infrastructure is the cluster a plan is made against.
type Infrastructure struct {
	APIVersion string      `yaml:"apiVersion"`
	Kind       string      `yaml:"kind"`
	Nodes      []Node      `yaml:"nodes"`
	DaemonSets []DaemonSet `yaml:"daemonsets,omitempty"`
}

type Node struct {
	Name        string            `yaml:"name"`
	Zone        string            `yaml:"zone,omitempty"`
	Rack        string            `yaml:"rack,omitempty"`
	Labels      map[string]string `yaml:"labels,omitempty"`
	Taints      []Taint           `yaml:"taints,omitempty"`
	Allocatable Resources         `yaml:"allocatable"`
	// GPUDevices is the number of GPU devices, each 1,000 milli-GPU (ir-v1.md §2).
	// Zero leaves GPU checked as one sum per node.
	GPUDevices int `yaml:"gpuDevices,omitempty"`
}

type Taint struct {
	Key    string `yaml:"key"`
	Value  string `yaml:"value,omitempty"`
	Effect string `yaml:"effect,omitempty"`
}

type DaemonSet struct {
	Name         string            `yaml:"name"`
	Resources    Resources         `yaml:"resources,omitempty"`
	NodeSelector map[string]string `yaml:"nodeSelector,omitempty"`
	Tolerations  []string          `yaml:"tolerations,omitempty"`
}

// Workloads is what is to be placed, grouped by namespace.
type Workloads struct {
	APIVersion string           `yaml:"apiVersion"`
	Kind       string           `yaml:"kind"`
	Namespaces map[string][]Pod `yaml:"namespaces"`
	Groups     []Group          `yaml:"groups,omitempty"`
}

// Pod is one declaration; `Replicas` of them are unrolled by the solver.
type Pod struct {
	Name           string            `yaml:"name"`
	Replicas       int               `yaml:"replicas,omitempty"`
	Requests       Resources         `yaml:"requests,omitempty"`
	Limits         *Limits           `yaml:"limits,omitempty"`
	NodeSelector   map[string]string `yaml:"nodeSelector,omitempty"`
	Tolerations    []Toleration      `yaml:"tolerations,omitempty"`
	Affinity       []string          `yaml:"affinity,omitempty"`
	AntiAffinity   []string          `yaml:"antiAffinity,omitempty"`
	TopologySpread *TopologySpread   `yaml:"topologySpread,omitempty"`
	Gang           string            `yaml:"gang,omitempty"`
	Usage          *Usage            `yaml:"usage,omitempty"`
	// GPUMilli is the milli-GPU needed on each of Requests.GPU devices (ir-v1.md §3.4).
	// Zero means whole devices.
	GPUMilli int `yaml:"gpuMilli,omitempty"`
	// Arrival is the optional arrival order index for in-order admission (ir-v1.md §3.5).
	Arrival *int `yaml:"arrival,omitempty"`
}

type Toleration struct {
	Key      string `yaml:"key"`
	Operator string `yaml:"operator,omitempty"`
	Value    string `yaml:"value,omitempty"`
	Effect   string `yaml:"effect,omitempty"`
}

type TopologySpread struct {
	MaxSkew     int    `yaml:"maxSkew"`
	TopologyKey string `yaml:"topologyKey"`
}

// Group is an explicitly declared gang. See ir-v1.md §3.2.
type Group struct {
	Name         string            `yaml:"name"`
	Members      []string          `yaml:"members"`
	MinMembers   int               `yaml:"min_members,omitempty"`
	Colocate     bool              `yaml:"colocate,omitempty"`
	NodeSelector map[string]string `yaml:"nodeSelector,omitempty"`
}

// Limits holds optional resource limits on a workload declaration (ir-v1.md §3).
type Limits struct {
	RAM    float64
	HasRAM bool
}

// IsZero reports whether l sets no limits so yaml omitempty omits an empty block.
//
// Example:
//
//	var l ir.Limits // l.IsZero() == true
func (l Limits) IsZero() bool {
	return !l.HasRAM
}

// MarshalYAML emits ram when HasRAM is true so explicit ram: 0 stays in the output.
//
// Example:
//
//	out, err := yaml.Marshal(&ir.Pod{Name: "p", Limits: &ir.Limits{RAM: 0, HasRAM: true}})
func (l Limits) MarshalYAML() (interface{}, error) {
	if !l.HasRAM {
		return nil, nil
	}
	return struct {
		RAM float64 `yaml:"ram"`
	}{RAM: l.RAM}, nil
}

// UnmarshalYAML decodes an IR v1 limits block, enforcing closed keys and tracking ram presence.
//
// Example:
//
//	var l ir.Limits
//	err := yaml.Unmarshal([]byte("ram: 64Gi\n"), &l)
func (l *Limits) UnmarshalYAML(node *yaml.Node) error {
	if node.Kind == 0 || node.Tag == "!!null" {
		*l = Limits{}
		return nil
	}
	if node.Kind != yaml.MappingNode {
		return fmt.Errorf("limits block has kind %v; expected a YAML mapping", node.Kind)
	}
	*l = Limits{}
	for i := 0; i+1 < len(node.Content); i += 2 {
		if err := l.decodeField(node.Content[i].Value, node.Content[i+1]); err != nil {
			return err
		}
	}
	return nil
}

func (l *Limits) decodeField(key string, val *yaml.Node) error {
	if key != "ram" {
		return fmt.Errorf("unknown limits field %q; expected ram", key)
	}
	if val.Kind == 0 || val.Tag == "!!null" {
		return nil
	}
	if val.Kind != yaml.ScalarNode {
		return fmt.Errorf("limits field %q has kind %v; expected a number or quantity string", "ram", val.Kind)
	}
	parsed, err := quantity.IRMemory(val.Value)
	if err != nil {
		return err
	}
	l.RAM = parsed
	l.HasRAM = true
	return nil
}

// Usage holds optional steady-state resource usage for a workload declaration.
type Usage struct {
	Window                  string     `yaml:"window,omitempty"`
	P50                     *Resources `yaml:"p50,omitempty"`
	P95                     *Resources `yaml:"p95,omitempty"`
	P99                     *Resources `yaml:"p99,omitempty"`
	Peak                    *Resources `yaml:"peak,omitempty"`
	ExceededRequestFraction float64    `yaml:"exceeded_request_fraction,omitempty"`
}

// Blueprint is the placement output of kuberina-engine and the input to kuberina render.
type Blueprint struct {
	APIVersion string            `yaml:"apiVersion"`
	Kind       string            `yaml:"kind"`
	Metadata   BlueprintMetadata `yaml:"metadata"`
	Solution   map[string]string `yaml:"solution"`
	// Unplaced lists the Pods left unplaced under admission (ir-v1.md §4.1).
	// kuberina render rejects a blueprint with unplaced Pods.
	Unplaced     []string                    `yaml:"unplaced,omitempty"`
	MemoryLimits map[string]NodeMemoryLimits `yaml:"memoryLimits,omitempty"`
}

type BlueprintMetadata struct {
	Feasible    bool `yaml:"feasible"`
	Pods        int  `yaml:"pods"`
	ActiveNodes int  `yaml:"activeNodes"`
	// Admission is "in-order" or "free" when Pods could be declined; Unplaced counts them.
	Admission    string `yaml:"admission,omitempty"`
	Unplaced     int    `yaml:"unplaced,omitempty"`
	PackMemoryBy string `yaml:"packMemoryBy,omitempty"`
}

// NodeMemoryLimits records per-node Pod memory limits against allocatable RAM.
type NodeMemoryLimits struct {
	Limits        float64 `yaml:"limits"`
	Allocatable   float64 `yaml:"allocatable"`
	Overcommitted bool    `yaml:"overcommitted"`
}

// NewInfrastructure returns an Infrastructure with its header already set.
func NewInfrastructure() *Infrastructure {
	return &Infrastructure{APIVersion: APIVersion, Kind: KindInfrastructure}
}

// NewWorkloads returns a Workloads document with its header already set.
func NewWorkloads() *Workloads {
	return &Workloads{
		APIVersion: APIVersion,
		Kind:       KindWorkloads,
		Namespaces: map[string][]Pod{},
	}
}
