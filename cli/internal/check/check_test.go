package check

import (
	"bytes"
	"math"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/AlexanderSlokov/kuberina/cli/internal/ir"
	"github.com/AlexanderSlokov/kuberina/cli/internal/termstyle"
)

const testInfraYAML = `apiVersion: kuberina.io/v1
kind: Infrastructure
nodes:
  - name: gpu-a
    labels: { accelerator: h100, tier: gpu }
    allocatable: { cpu: 10, ram: 64Gi, gpu: 2, disk: { read: 1000, write: 1000 } }
    gpuDevices: 2
  - name: std-a
    labels: { tier: standard }
    allocatable: { cpu: 8, ram: 32Gi, gpu: 0 }
daemonsets:
  - name: monitor
    resources: { cpu: 1, ram: 2Gi }
`

const testWorkloadsYAML = `apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  ai:
    - name: trainer
      replicas: 2
      requests: { cpu: 4, ram: 16Gi, gpu: 1 }
      gpuMilli: 600
      nodeSelector: { accelerator: h100 }
      antiAffinity: ["ai/trainer"]
    - name: server
      replicas: 1
      requests: { cpu: 2, ram: 8Gi }
      affinity: ["ai/trainer"]
`

func parseFixture(t *testing.T, infraY, wlY, bpY string) (*ir.Infrastructure, *ir.Workloads, *ir.Blueprint) {
	t.Helper()
	infra, err := ir.ParseInfrastructure([]byte(infraY), "infra.yaml")
	if err != nil {
		t.Fatalf("ParseInfrastructure: %v", err)
	}
	wl, err := ir.ParseWorkloads([]byte(wlY), "workloads.yaml")
	if err != nil {
		t.Fatalf("ParseWorkloads: %v", err)
	}
	bp, err := ir.ParseBlueprintDocument([]byte(bpY), "blueprint.yaml")
	if err != nil {
		t.Fatalf("ParseBlueprintDocument: %v", err)
	}
	return infra, wl, bp
}

func TestEvaluateCleanBlueprintAndHTML(t *testing.T) {
	bpYAML := `apiVersion: kuberina.io/v1
kind: Blueprint
metadata: { feasible: true, pods: 3, activeNodes: 2 }
solution:
  ai/trainer-0000: gpu-a
  ai/trainer-0001: gpu-a
  ai/server-0: std-a
`
	infra, wl, bp := parseFixture(t, testInfraYAML, testWorkloadsYAML, bpYAML)
	report, err := Evaluate(infra, wl, bp)
	if err != nil {
		t.Fatalf("Evaluate: %v", err)
	}
	if report.HasHardViolations() {
		t.Fatalf("expected 0 hard violations, got %+v", report)
	}
	// trainer-0000 and trainer-0001 share gpu-a (1 anti-affinity pair), server-0 on std-a (1 unmet affinity).
	if report.AffinityViolations != 2 {
		t.Fatalf("got %d affinity violations, want 2", report.AffinityViolations)
	}
	htmlPath := filepath.Join(t.TempDir(), "report.html")
	if err := WriteHTML(htmlPath, report); err != nil {
		t.Fatalf("WriteHTML: %v", err)
	}
	raw, err := os.ReadFile(htmlPath)
	if err != nil {
		t.Fatalf("ReadFile: %v", err)
	}
	if !strings.Contains(string(raw), "Kuberina Blueprint Check") || !strings.Contains(string(raw), "gpu-a") {
		t.Fatalf("HTML report missing expected headings or node names")
	}
	var out bytes.Buffer
	FormatReport(&out, report, htmlPath, termstyle.Palette{Color: false})
	if strings.Contains(out.String(), "\x1b[") || !strings.Contains(out.String(), "Check passed:") {
		t.Fatalf("unexpected console report: %q", out.String())
	}
}

func TestEvaluateDetectsCapacitySelectorAndGPUDeviceViolations(t *testing.T) {
	wlYAML := `apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  ai:
    - name: heavy
      replicas: 3
      requests: { cpu: 4, ram: 8Gi, gpu: 1 }
      gpuMilli: 600
      nodeSelector: { accelerator: h100 }
`
	bpYAML := `apiVersion: kuberina.io/v1
kind: Blueprint
metadata: { feasible: false, pods: 3, activeNodes: 1 }
solution:
  ai/heavy-0000: gpu-a
  ai/heavy-0001: gpu-a
  ai/heavy-0002: gpu-a
`
	infra, wl, bp := parseFixture(t, testInfraYAML, wlYAML, bpYAML)
	report, err := Evaluate(infra, wl, bp)
	if err != nil {
		t.Fatalf("Evaluate: %v", err)
	}
	if !report.HasHardViolations() {
		t.Fatal("expected hard violations")
	}
	// gpu-a effective CPU = 10 - 1 = 9; 3*4 = 12 => overflow 3.0.
	if math.Abs(report.CapacityOverflow[ir.DimCPU]-3.0) > 1e-9 {
		t.Fatalf("CPU overflow = %v, want 3.0", report.CapacityOverflow[ir.DimCPU])
	}
	// 3 Pods of 600 mGPU sum to 1.8 <= 2.0 GPUs, yet cannot fit on 2 physical devices.
	if len(report.GPUDeviceViolations) != 1 || report.GPUDeviceViolations[0] != "gpu-a" {
		t.Fatalf("GPUDeviceViolations = %v, want [gpu-a]", report.GPUDeviceViolations)
	}
}

func TestEvaluateDetectsInOrderAdmissionViolation(t *testing.T) {
	infraYAML := `nodes:
  - name: gpu-a
    allocatable: { cpu: 32, gpu: 8 }
    gpuDevices: 8
`
	wlYAML := `namespaces:
  ai:
    - name: a
      requests: { cpu: 1, gpu: 4 }
      arrival: 1
    - name: b
      requests: { cpu: 1, gpu: 4 }
      arrival: 2
    - name: c
      requests: { cpu: 1, gpu: 2 }
      arrival: 3
`
	bpYAML := `metadata:
  feasible: true
  pods: 2
  activeNodes: 1
  admission: in-order
  unplaced: 1
solution:
  ai/a-0: gpu-a
  ai/c-0: gpu-a
unplaced:
  - ai/b-0
`
	infra, wl, bp := parseFixture(t, infraYAML, wlYAML, bpYAML)
	report, err := Evaluate(infra, wl, bp)
	if err != nil {
		t.Fatalf("Evaluate: %v", err)
	}
	if len(report.InOrderViolations) != 1 || report.InOrderViolations[0].Unplaced != "ai/b-0" || report.InOrderViolations[0].Later != "ai/c-0" {
		t.Fatalf("InOrderViolations = %+v; want b-0 -> c-0", report.InOrderViolations)
	}
}

func TestFitsOnDevicesExhaustiveSearch(t *testing.T) {
	// 2 devices of 1000 mGPU: (600, 400) + (600, 400) fits; three 600s do not.
	if !FitsOnDevices(2, []DeviceShape{{1, 600}, {1, 600}, {1, 400}, {1, 400}}) {
		t.Fatal("expected exact packing onto 2 devices to fit")
	}
	if FitsOnDevices(2, []DeviceShape{{1, 600}, {1, 600}, {1, 600}}) {
		t.Fatal("three 600 mGPU Pods cannot fit on 2 devices")
	}
}

func TestPlacementProblemsDetectsMissingDuplicateAndUnknown(t *testing.T) {
	pods := []UnrolledPod{{Identity: "ns/a-0"}, {Identity: "ns/b-0"}}
	problems := PlacementProblems(pods, map[string]string{"ns/a-0": "n1", "ns/ghost-0": "n1"}, []string{"ns/a-0"})
	if len(problems) != 3 {
		t.Fatalf("got %d problems (%v), want 3", len(problems), problems)
	}
}
