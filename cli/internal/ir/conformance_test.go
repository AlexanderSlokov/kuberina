package ir

import (
	"math"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"gopkg.in/yaml.v3"
)

const goldenInfraYAML = `apiVersion: kuberina.io/v1
kind: Infrastructure
nodes:
  - name: gpu-001
    zone: az-1
    rack: r14
    labels: { accelerator: h100 }
    taints:
      - key: dedicated
        value: ml
        effect: NoSchedule
    allocatable:
      cpu: 64000m
      ram: 256Gi
      gpu: 8
      storage: 2Ti
      disk: { read: 2G, write: 2000 }
      network: { in: 10G, out: 10000M }
    gpuDevices: 8
  - name: cpu-001
    allocatable:
      cpu: 16
      ram: 64
      gpu: 0
daemonsets:
  - name: node-exporter
    resources:
      cpu: 100m
      ram: 128Mi
    nodeSelector: {}
    tolerations: [dedicated]
`

const goldenWorkloadsYAML = `apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  ai:
    - name: trainer
      replicas: 2
      requests:
        cpu: 4000m
        ram: 32Gi
        gpu: 1
        storage: 100Gi
        disk: { read: 500M, write: 500 }
        network: { in: 1G, out: 1000 }
      limits:
        ram: 64Gi
      nodeSelector: { accelerator: h100 }
      tolerations:
        - key: dedicated
          operator: Equal
          value: ml
          effect: NoSchedule
      affinity: ["ai/parameter-server"]
      antiAffinity: ["ai/trainer"]
      topologySpread:
        maxSkew: 1
        topologyKey: zone
      gang: training-job
      usage:
        window: 720h
        p50: { cpu: 900m, ram: 3Gi }
        p95: { cpu: 2.4, ram: 5Gi }
        p99: { cpu: 3.1, ram: 6Gi }
        peak: { cpu: 4.6, ram: 7Gi }
        exceeded_request_fraction: 0.004
      arrival: 0
    - name: inference
      requests: { cpu: 4, gpu: 1 }
      gpuMilli: 500
      arrival: 17
groups:
  - name: training-job
    members: ["ai/trainer"]
    min_members: 2
    colocate: true
    nodeSelector: { accelerator: h100 }
`

func TestParseInfrastructureUnitsAndOmittedVsZeroCapacity(t *testing.T) {
	infra, err := ParseInfrastructure([]byte(goldenInfraYAML), "golden_infra.yaml")
	if err != nil {
		t.Fatalf("ParseInfrastructure: %v", err)
	}
	if len(infra.Nodes) != 2 || len(infra.DaemonSets) != 1 {
		t.Fatalf("got %d nodes, %d daemonsets; want 2, 1", len(infra.Nodes), len(infra.DaemonSets))
	}
	gpuCap := infra.Nodes[0].Allocatable.CapacityVector()
	wantGPU := Vector8D{64, 256, 8, 2048, 2000, 2000, 10000, 10000}
	assertVectorClose(t, "gpu-001 capacity", gpuCap, wantGPU)

	cpuNode := infra.Nodes[1]
	if !cpuNode.Allocatable.Has(DimGPU) {
		t.Fatal("explicit gpu: 0 must be marked declared")
	}
	if cpuNode.Allocatable.Has(DimStorage) || cpuNode.Allocatable.Has(DimDiskRead) {
		t.Fatal("omitted dimensions must stay undeclared")
	}
	cpuCap := cpuNode.Allocatable.CapacityVector()
	if cpuCap[DimGPU] != 0 {
		t.Fatalf("explicit gpu: 0 became %v; want 0", cpuCap[DimGPU])
	}
	if !math.IsInf(cpuCap[DimStorage], 1) || !math.IsInf(cpuCap[DimNetOut], 1) {
		t.Fatalf("omitted capacity dimensions must be +Inf, got %v", cpuCap)
	}
	dsDemand := infra.DaemonSets[0].Resources.DemandVector()
	assertVectorClose(t, "daemonset demand", dsDemand, Vector8D{0.1, 0.125, 0, 0, 0, 0, 0, 0})
}

func TestParseInfrastructureReconcilesGPUDevices(t *testing.T) {
	omittedGPU := `nodes:
  - name: gpu-a
    gpuDevices: 4
    allocatable: { cpu: 32 }
`
	infra, err := ParseInfrastructure([]byte(omittedGPU), "infra.yaml")
	if err != nil {
		t.Fatalf("omitted allocatable.gpu with gpuDevices should succeed: %v", err)
	}
	if infra.Nodes[0].Allocatable.CapacityVector()[DimGPU] != 4 {
		t.Fatalf("got gpu capacity %v; want 4", infra.Nodes[0].Allocatable.CapacityVector()[DimGPU])
	}

	mismatch := `nodes:
  - name: gpu-a
    gpuDevices: 4
    allocatable: { cpu: 32, gpu: 8 }
`
	if _, err := ParseInfrastructure([]byte(mismatch), "infra.yaml"); err == nil || !strings.Contains(err.Error(), "gpu-a") {
		t.Fatalf("expected error naming gpu-a on gpuDevices mismatch, got %v", err)
	}
}

func TestParseWorkloadsUnitsLimitsArrivalUsageAndGroups(t *testing.T) {
	wl, err := ParseWorkloads([]byte(goldenWorkloadsYAML), "golden_workloads.yaml")
	if err != nil {
		t.Fatalf("ParseWorkloads: %v", err)
	}
	pods := wl.Namespaces["ai"]
	if len(pods) != 2 {
		t.Fatalf("got %d declarations; want 2", len(pods))
	}
	trainer := pods[0]
	assertVectorClose(t, "trainer demand", trainer.Requests.DemandVector(),
		Vector8D{4, 32, 1, 100, 500, 500, 1000, 1000})
	if trainer.Limits == nil || !trainer.Limits.HasRAM || math.Abs(trainer.Limits.RAM-64) > 1e-9 {
		t.Fatalf("limits.ram not parsed: %+v", trainer.Limits)
	}
	if trainer.Arrival == nil || *trainer.Arrival != 0 {
		t.Fatalf("arrival: 0 must be distinct from nil, got %v", trainer.Arrival)
	}
	if trainer.Usage == nil || math.Abs(trainer.Usage.P50.CPU-0.9) > 1e-9 {
		t.Fatalf("usage.p50.cpu not parsed: %+v", trainer.Usage)
	}
	inf := pods[1]
	if inf.Limits != nil {
		t.Fatalf("omitted limits must stay nil, got %+v", inf.Limits)
	}
	if inf.GPUMilli != 500 || inf.Arrival == nil || *inf.Arrival != 17 {
		t.Fatalf("inference fields wrong: gpuMilli=%d arrival=%v", inf.GPUMilli, inf.Arrival)
	}
	if len(wl.Groups) != 1 || !wl.Groups[0].Colocate || wl.Groups[0].MinMembers != 2 {
		t.Fatalf("groups not parsed: %+v", wl.Groups)
	}
}

func TestParseWorkloadsAcceptsZeroRamLimitAndRejectsObservedAndUnknownLimitsKey(t *testing.T) {
	zeroYAML := "namespaces:\n  ai:\n    - name: z\n      limits: { ram: 0 }\n"
	wl, err := ParseWorkloads([]byte(zeroYAML), "zero.yaml")
	if err != nil {
		t.Fatalf("explicit limits.ram: 0 must parse: %v", err)
	}
	z := wl.Namespaces["ai"][0]
	if z.Limits == nil || !z.Limits.HasRAM || z.Limits.RAM != 0 {
		t.Fatalf("explicit limits.ram: 0 lost HasRAM: %+v", z.Limits)
	}
	rejectCases := []struct {
		body string
		want string
	}{
		{"namespaces:\n  ai:\n    - name: p\n      observed: { window: 24h }\n", "observed"},
		{"namespaces:\n  ai:\n    - name: p\n      limits: { cpu: 4 }\n", "cpu"},
		{"namespaces:\n  ai:\n    - name: p\n      limits: 64\n", "mapping"},
		{"namespaces:\n  ai:\n    - name: p\n      limits: { ram: [64] }\n", "quantity"},
	}
	for _, tc := range rejectCases {
		if _, err := ParseWorkloads([]byte(tc.body), "bad.yaml"); err == nil || !strings.Contains(err.Error(), tc.want) {
			t.Fatalf("expected error containing %q for %q, got %v", tc.want, tc.body, err)
		}
	}
}

func TestParseRejectsFlatIOUnknownFieldsAndWrongHeader(t *testing.T) {
	cases := []struct {
		name string
		fn   func() error
		want string
	}{
		{
			name: "flat disk_read",
			fn: func() error {
				_, err := ParseInfrastructure([]byte("nodes:\n  - name: n1\n    allocatable: { disk_read: 500 }\n"), "i.yaml")
				return err
			},
			want: "disk_read",
		},
		{
			name: "unknown top-level key",
			fn: func() error {
				_, err := ParseWorkloads([]byte("namespaces: {}\nextra: true\n"), "w.yaml")
				return err
			},
			want: "extra",
		},
		{
			name: "wrong apiVersion",
			fn: func() error {
				_, err := ParseInfrastructure([]byte("apiVersion: kuberina.io/v2\nkind: Infrastructure\nnodes: []\n"), "i.yaml")
				return err
			},
			want: "kuberina.io/v2",
		},
		{
			name: "wrong kind",
			fn: func() error {
				_, err := ParseWorkloads([]byte("apiVersion: kuberina.io/v1\nkind: Infrastructure\n"), "w.yaml")
				return err
			},
			want: "Workloads",
		},
	}
	for _, tc := range cases {
		err := tc.fn()
		if err == nil || !strings.Contains(err.Error(), tc.want) {
			t.Errorf("%s: got err=%v; want substring %q", tc.name, err, tc.want)
		}
	}
}

func TestLoadBlueprintDocumentAcceptsInfeasibleAndPartialPlans(t *testing.T) {
	body := `apiVersion: kuberina.io/v1
kind: Blueprint
metadata:
  feasible: false
  pods: 1
  activeNodes: 1
  admission: free
  unplaced: 1
solution:
  ai/a-0: n1
unplaced:
  - ai/b-0
`
	bp, err := ParseBlueprintDocument([]byte(body), "bp.yaml")
	if err != nil {
		t.Fatalf("ParseBlueprintDocument must accept infeasible/partial blueprints for check: %v", err)
	}
	if bp.Metadata.Feasible || len(bp.Unplaced) != 1 {
		t.Fatalf("unexpected blueprint fields: %+v", bp)
	}
}

func TestBlueprintPackMemoryByAndMemoryLimitsRoundTrip(t *testing.T) {
	body := `apiVersion: kuberina.io/v1
kind: Blueprint
metadata:
  feasible: true
  pods: 2
  activeNodes: 1
  packMemoryBy: usage-p99
solution:
  ai/a-0: node-a
  ai/b-0: node-a
memoryLimits:
  node-a:
    limits: 16
    allocatable: 12
    overcommitted: true
`
	bp, err := ParseBlueprintDocument([]byte(body), "bp-mem.yaml")
	if err != nil {
		t.Fatalf("ParseBlueprintDocument: %v", err)
	}
	if bp.Metadata.PackMemoryBy != "usage-p99" {
		t.Fatalf("PackMemoryBy = %q, want usage-p99", bp.Metadata.PackMemoryBy)
	}
	wantLimits := map[string]NodeMemoryLimits{
		"node-a": {Limits: 16, Allocatable: 12, Overcommitted: true},
	}
	if !reflect.DeepEqual(bp.MemoryLimits, wantLimits) {
		t.Fatalf("MemoryLimits = %+v, want %+v", bp.MemoryLimits, wantLimits)
	}
	encoded, err := yaml.Marshal(bp)
	if err != nil {
		t.Fatalf("yaml.Marshal: %v", err)
	}
	roundTrip, err := ParseBlueprintDocument(encoded, "roundtrip.yaml")
	if err != nil {
		t.Fatalf("ParseBlueprintDocument round-trip: %v", err)
	}
	if roundTrip.Metadata.PackMemoryBy != "usage-p99" || !reflect.DeepEqual(roundTrip.MemoryLimits, wantLimits) {
		t.Fatalf("round-trip mismatch: %+v", roundTrip)
	}
}

func TestBlueprintOmitsEmptyPackMemoryByAndMemoryLimitsOnMarshal(t *testing.T) {
	bp := &Blueprint{
		APIVersion: APIVersion,
		Kind:       KindBlueprint,
		Metadata:   BlueprintMetadata{Feasible: true, Pods: 1, ActiveNodes: 1},
		Solution:   map[string]string{"ai/a-0": "node-a"},
	}
	encoded, err := yaml.Marshal(bp)
	if err != nil {
		t.Fatalf("yaml.Marshal: %v", err)
	}
	text := string(encoded)
	if strings.Contains(text, "packMemoryBy") || strings.Contains(text, "memoryLimits") {
		t.Fatalf("unexpected empty memory fields in marshaled YAML:\n%s", text)
	}
}

func TestCommittedEngineTestdataLoadsCleanly(t *testing.T) {
	dir := filepath.Join("..", "..", "..", "engine", "testdata")
	for _, prefix := range []string{"homelab", "irina", "gpu_devices", "admission"} {
		if _, err := LoadInfrastructure(filepath.Join(dir, prefix+"_infra.yaml")); err != nil {
			t.Fatalf("%s_infra.yaml: %v", prefix, err)
		}
		if _, err := LoadWorkloads(filepath.Join(dir, prefix+"_workloads.yaml")); err != nil {
			t.Fatalf("%s_workloads.yaml: %v", prefix, err)
		}
	}
}

func assertVectorClose(t *testing.T, label string, got, want Vector8D) {
	t.Helper()
	for d := Dimension(0); d < DimCount; d++ {
		if math.Abs(got[d]-want[d]) > 1e-9 {
			t.Errorf("%s[%s] = %v, want %v", label, DimensionNames[d], got[d], want[d])
		}
	}
}
