package solve

import (
	"bytes"
	"errors"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/AlexanderSlokov/kuberina/cli/internal/termstyle"
)

// FakeEngineRunner records invocations and writes a fixture blueprint to --out.
type FakeEngineRunner struct {
	RecordedEngine string
	RecordedArgs   []string
	BlueprintYAML  string
	ExitCode       int
	RunErr         error
}

// Run simulates kuberina-engine by writing BlueprintYAML to the --out flag path.
func (f *FakeEngineRunner) Run(enginePath string, args []string, stdout, stderr io.Writer) (int, error) {
	f.RecordedEngine = enginePath
	f.RecordedArgs = append([]string(nil), args...)
	if f.RunErr != nil {
		return 1, f.RunErr
	}
	if f.BlueprintYAML != "" {
		outPath := argValue(args, "--out")
		if err := os.WriteFile(outPath, []byte(f.BlueprintYAML), 0o644); err != nil {
			return 1, err
		}
	}
	return f.ExitCode, nil
}

func argValue(args []string, flagName string) string {
	for i := 0; i+1 < len(args); i++ {
		if args[i] == flagName {
			return args[i+1]
		}
	}
	return ""
}

const solveInfraYAML = `apiVersion: kuberina.io/v1
kind: Infrastructure
nodes:
  - name: n1
    allocatable: { cpu: 8, ram: 16Gi }
`

const solveWorkloadsYAML = `apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  app:
    - name: web
      replicas: 1
      requests: { cpu: 4, ram: 8Gi }
`

const validBlueprintYAML = `apiVersion: kuberina.io/v1
kind: Blueprint
metadata: { feasible: true, pods: 1, activeNodes: 1 }
solution:
  app/web-0: n1
`

const brokenBlueprintYAML = `apiVersion: kuberina.io/v1
kind: Blueprint
metadata: { feasible: true, pods: 1, activeNodes: 1 }
solution:
  app/web-0: missing-node
`

func writeSolveFixtures(t *testing.T) (string, string, string) {
	t.Helper()
	dir := t.TempDir()
	infra := filepath.Join(dir, "infra.yaml")
	wl := filepath.Join(dir, "workloads.yaml")
	out := filepath.Join(dir, "blueprint.yaml")
	if err := os.WriteFile(infra, []byte(solveInfraYAML), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(wl, []byte(solveWorkloadsYAML), 0o644); err != nil {
		t.Fatal(err)
	}
	return infra, wl, out
}

func TestExecutePassesWhenEngineAndCheckSucceed(t *testing.T) {
	infra, wl, out := writeSolveFixtures(t)
	fake := &FakeEngineRunner{BlueprintYAML: validBlueprintYAML, ExitCode: 0}
	headroom := 20.0
	opts := Options{
		InfraPath:     infra,
		WorkloadsPath: wl,
		OutPath:       out,
		Headroom:      &headroom,
		NoColor:       true,
	}
	var stdout, stderr bytes.Buffer
	code, err := Execute(opts, "/fake/kuberina-engine", fake, &stdout, &stderr, termstyle.Palette{})
	if err != nil || code != 0 {
		t.Fatalf("got code=%d err=%v; want 0, nil", code, err)
	}
	joined := strings.Join(fake.RecordedArgs, " ")
	for _, want := range []string{"--headroom 20", "--no-color", "--out " + out} {
		if !strings.Contains(joined, want) {
			t.Errorf("engine args %q missing %q", joined, want)
		}
	}
	if !strings.Contains(stdout.String(), "Check passed: 0 hard constraint violations.") {
		t.Errorf("missing check pass line in stdout: %q", stdout.String())
	}
}

func TestExecuteFailsWhenIndependentCheckFindsViolation(t *testing.T) {
	infra, wl, out := writeSolveFixtures(t)
	fake := &FakeEngineRunner{BlueprintYAML: brokenBlueprintYAML, ExitCode: 0}
	opts := Options{InfraPath: infra, WorkloadsPath: wl, OutPath: out, NoColor: true}
	var stdout, stderr bytes.Buffer
	code, err := Execute(opts, "/fake/kuberina-engine", fake, &stdout, &stderr, termstyle.Palette{})
	if err == nil || code == 0 {
		t.Fatalf("expected non-zero exit when check fails, got code=%d err=%v", code, err)
	}
}

func TestExecutePreservesReserveNotMetExitCodeTwo(t *testing.T) {
	infra, wl, out := writeSolveFixtures(t)
	fake := &FakeEngineRunner{BlueprintYAML: validBlueprintYAML, ExitCode: 2}
	opts := Options{InfraPath: infra, WorkloadsPath: wl, OutPath: out}
	var stdout, stderr bytes.Buffer
	code, err := Execute(opts, "/fake/kuberina-engine", fake, &stdout, &stderr, termstyle.Palette{})
	if err != nil || code != 2 {
		t.Fatalf("got code=%d err=%v; want 2, nil", code, err)
	}
}

func TestLocateEngineFollowsPrecedenceOrder(t *testing.T) {
	dir := t.TempDir()
	flagBin := filepath.Join(dir, "flag-engine")
	envBin := filepath.Join(dir, "env-engine")
	if err := os.WriteFile(flagBin, []byte("bin"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(envBin, []byte("bin"), 0o755); err != nil {
		t.Fatal(err)
	}
	noLookup := func(string) (string, error) { return "", errors.New("not found") }
	noExists := func(string) bool { return false }

	got, err := LocateEngine(flagBin, envBin, "", noLookup, noExists)
	if err != nil || got != flagBin {
		t.Fatalf("flag precedence failed: got %q err=%v", got, err)
	}
	got, err = LocateEngine("", envBin, "", noLookup, noExists)
	if err != nil || got != envBin {
		t.Fatalf("env precedence failed: got %q err=%v", got, err)
	}
	sibling := filepath.Join("/opt/kuberina", EngineBinaryName())
	got, err = LocateEngine("", "", "/opt/kuberina/kuberina", noLookup, func(p string) bool { return p == sibling })
	if err != nil || got != sibling {
		t.Fatalf("sibling lookup failed: got %q err=%v", got, err)
	}
	got, err = LocateEngine("", "", "", func(string) (string, error) { return "/usr/bin/kuberina-engine", nil }, noExists)
	if err != nil || got != "/usr/bin/kuberina-engine" {
		t.Fatalf("PATH lookup failed: got %q err=%v", got, err)
	}
	if _, err := LocateEngine("", "", "", noLookup, noExists); err == nil {
		t.Fatal("expected error when no engine candidate exists")
	}
}

func TestBuildEngineArgsAndVerifyUsePackMemoryBy(t *testing.T) {
	dir := t.TempDir()
	infra := filepath.Join(dir, "infra.yaml")
	wl := filepath.Join(dir, "workloads.yaml")
	out := filepath.Join(dir, "blueprint.yaml")
	if err := os.WriteFile(infra, []byte(solveInfraYAML), 0o644); err != nil {
		t.Fatal(err)
	}
	wlP99 := `apiVersion: kuberina.io/v1
kind: Workloads
namespaces:
  app:
    - name: web
      replicas: 1
      requests: { cpu: 4, ram: 8Gi }
      usage:
        p99: { ram: 20Gi }
`
	if err := os.WriteFile(wl, []byte(wlP99), 0o644); err != nil {
		t.Fatal(err)
	}
	args := BuildEngineArgs(Options{
		InfraPath: infra, WorkloadsPath: wl, OutPath: out, PackMemoryBy: "usage-p99",
	})
	if got := argValue(args, "--pack-memory-by"); got != "usage-p99" {
		t.Fatalf("BuildEngineArgs --pack-memory-by = %q, want usage-p99", got)
	}

	fake := &FakeEngineRunner{BlueprintYAML: validBlueprintYAML, ExitCode: 0}
	var stdout, stderr bytes.Buffer
	code, err := Execute(
		Options{InfraPath: infra, WorkloadsPath: wl, OutPath: out, PackMemoryBy: "usage-p99", NoColor: true},
		"/fake/kuberina-engine", fake, &stdout, &stderr, termstyle.Palette{},
	)
	if err == nil || code == 0 {
		t.Fatalf("expected RAM overflow under usage-p99 (20Gi > 16Gi), got code=%d err=%v", code, err)
	}
	if !strings.Contains(stdout.String(), "RAM: 4.00 over capacity") {
		t.Fatalf("expected RAM overflow in check output, got:\n%s", stdout.String())
	}
}

func TestExecuteRejectsInvalidPackMemoryBy(t *testing.T) {
	infra, wl, out := writeSolveFixtures(t)
	fake := &FakeEngineRunner{BlueprintYAML: validBlueprintYAML, ExitCode: 0}
	var stdout, stderr bytes.Buffer
	code, err := Execute(
		Options{InfraPath: infra, WorkloadsPath: wl, OutPath: out, PackMemoryBy: "bogus"},
		"/fake/kuberina-engine", fake, &stdout, &stderr, termstyle.Palette{},
	)
	if err == nil || code != 1 {
		t.Fatalf("got code=%d err=%v; want 1, error", code, err)
	}
	for _, token := range []string{"bogus", "request", "usage-p99", "usage-peak", "limit"} {
		if !strings.Contains(err.Error(), token) {
			t.Fatalf("error %q missing %q", err.Error(), token)
		}
	}
	if len(fake.RecordedArgs) != 0 {
		t.Fatalf("engine should not run on invalid PackMemoryBy, got args=%v", fake.RecordedArgs)
	}
}
