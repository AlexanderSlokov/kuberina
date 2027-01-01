package main

import (
	"bytes"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const sampleBlueprint = `apiVersion: kuberina.io/v1
kind: Blueprint
metadata:
  feasible: true
  pods: 3
  activeNodes: 2
solution:
  ai/trainer-0000: gpu-a
  ai/trainer-0001: gpu-b
  ai/parameter-server-0: gpu-a
`

func TestConvertAndRenderEndToEnd(t *testing.T) {
	tmp := t.TempDir()
	infraOut := filepath.Join(tmp, "infra.yaml")
	workloadsOut := filepath.Join(tmp, "workloads.yaml")
	manifestsDir := filepath.Join("..", "..", "testdata", "manifests")

	var stdout, stderr bytes.Buffer
	err := run(
		"convert",
		[]string{"--no-color", "--out-infra", infraOut, "--out-workloads", workloadsOut, manifestsDir},
		false,
		strings.NewReader(""),
		&stdout,
		&stderr,
	)
	if err != nil {
		t.Fatalf("convert failed: %v\nstderr: %s", err, stderr.String())
	}
	if strings.Contains(stderr.String(), "\x1b[") {
		t.Fatalf("expected no ANSI escape sequences under --no-color, got: %q", stderr.String())
	}

	bpPath := filepath.Join(tmp, "blueprint.yaml")
	if err := os.WriteFile(bpPath, []byte(sampleBlueprint), 0o644); err != nil {
		t.Fatalf("writing blueprint: %v", err)
	}
	plannedDir := filepath.Join(tmp, "planned")
	stderr.Reset()
	err = run(
		"render",
		[]string{"--blueprint", bpPath, "--out", plannedDir, manifestsDir},
		true,
		strings.NewReader(""),
		&stdout,
		&stderr,
	)
	if err != nil {
		t.Fatalf("render failed: %v\nstderr: %s", err, stderr.String())
	}
	renderedWorkloads, err := os.ReadFile(filepath.Join(plannedDir, "workloads.yaml"))
	if err != nil {
		t.Fatalf("reading rendered workloads: %v", err)
	}
	if !strings.Contains(string(renderedWorkloads), "kubernetes.io/hostname") {
		t.Fatalf("expected nodeAffinity in rendered workloads, got:\n%s", renderedWorkloads)
	}

	stdout.Reset()
	stderr.Reset()
	htmlOut := filepath.Join(tmp, "dashboard.html")
	err = run(
		"check",
		[]string{"--no-color", "--infra", infraOut, "--workloads", workloadsOut, "--blueprint", bpPath, "--html", htmlOut},
		false,
		strings.NewReader(""),
		&stdout,
		&stderr,
	)
	if err != nil {
		t.Fatalf("check failed: %v\nstdout: %s\nstderr: %s", err, stdout.String(), stderr.String())
	}
	if !strings.Contains(stdout.String(), "Check passed: 0 hard constraint violations.") {
		t.Fatalf("unexpected check output: %q", stdout.String())
	}
}

func TestVersionPrintsSemanticVersion(t *testing.T) {
	var stdout, stderr bytes.Buffer
	if err := run("--version", nil, false, strings.NewReader(""), &stdout, &stderr); err != nil {
		t.Fatalf("--version failed: %v", err)
	}
	if strings.TrimSpace(stdout.String()) != "kuberina "+Version {
		t.Fatalf("got %q; want %q", stdout.String(), "kuberina "+Version)
	}
}

func TestStripGlobalNoColor(t *testing.T) {
	noColor, rest := stripGlobalNoColor([]string{"--no-color", "convert", "k8s"})
	if !noColor || len(rest) != 2 || rest[0] != "convert" {
		t.Fatalf("got noColor=%v rest=%v; expected true and [convert k8s]", noColor, rest)
	}
}

func TestUnknownCommandNamesExpectedVerbs(t *testing.T) {
	var stdout, stderr bytes.Buffer
	err := run("in", nil, false, strings.NewReader(""), &stdout, &stderr)
	if err == nil || !strings.Contains(err.Error(), "expected \"convert\"") {
		t.Fatalf("got err=%v; expected unknown command error naming valid subcommands", err)
	}
}

func TestSolveFlagsPackMemoryByAndHeadroomHelp(t *testing.T) {
	opts, err := parseSolveFlags(
		[]string{"--infra", "i.yaml", "--workloads", "w.yaml", "--pack-memory-by", "usage-p99"},
		true, io.Discard,
	)
	if err != nil || opts.PackMemoryBy != "usage-p99" {
		t.Fatalf("parseSolveFlags got opts=%+v err=%v; want PackMemoryBy=usage-p99", opts, err)
	}

	_, err = parseSolveFlags(
		[]string{"--infra", "i.yaml", "--workloads", "w.yaml", "--pack-memory-by", "invalid-mode"},
		true, io.Discard,
	)
	if err == nil {
		t.Fatal("expected error for invalid --pack-memory-by")
	}
	for _, token := range []string{"invalid-mode", "request", "usage-p99", "usage-peak", "limit"} {
		if !strings.Contains(err.Error(), token) {
			t.Fatalf("error %q missing %q", err.Error(), token)
		}
	}

	var stdout, stderr bytes.Buffer
	if err := run("solve", []string{"--help"}, true, strings.NewReader(""), &stdout, &stderr); err != nil {
		t.Fatalf("solve --help: %v", err)
	}
	help := stderr.String()
	for _, want := range []string{"-pack-memory-by", "cluster growth", "out-of-memory (OOM) kills"} {
		if !strings.Contains(help, want) {
			t.Fatalf("solve --help missing %q:\n%s", want, help)
		}
	}
}

func TestCheckCommandPackMemoryByFlag(t *testing.T) {
	tmp := t.TempDir()
	infraPath := filepath.Join(tmp, "infra.yaml")
	wlPath := filepath.Join(tmp, "workloads.yaml")
	bpPath := filepath.Join(tmp, "blueprint.yaml")
	writeCheckFixtures(t, infraPath, wlPath, bpPath)

	var stdout, stderr bytes.Buffer
	err := run(
		"check",
		[]string{"--no-color", "--infra", infraPath, "--workloads", wlPath, "--blueprint", bpPath, "--pack-memory-by", "limit"},
		false, strings.NewReader(""), &stdout, &stderr,
	)
	if err == nil || !strings.Contains(stdout.String(), "RAM: 4.00 over capacity") {
		t.Fatalf("expected limit overflow under --pack-memory-by limit, got err=%v stdout=%q", err, stdout.String())
	}

	stdout.Reset()
	err = run(
		"check",
		[]string{"--no-color", "--infra", infraPath, "--workloads", wlPath, "--blueprint", bpPath, "--pack-memory-by", "bad"},
		false, strings.NewReader(""), &stdout, &stderr,
	)
	if err == nil || !strings.Contains(err.Error(), "bad") {
		t.Fatalf("expected invalid --pack-memory-by error, got %v", err)
	}
}

func writeCheckFixtures(t *testing.T, infraPath, wlPath, bpPath string) {
	t.Helper()
	infra := "apiVersion: kuberina.io/v1\nkind: Infrastructure\nnodes:\n  - name: n1\n    allocatable: { cpu: 8, ram: 8Gi }\n"
	wl := "apiVersion: kuberina.io/v1\nkind: Workloads\nnamespaces:\n  app:\n    - name: api\n      requests: { cpu: 1, ram: 4Gi }\n      limits: { ram: 12Gi }\n"
	bp := "apiVersion: kuberina.io/v1\nkind: Blueprint\nmetadata: { feasible: true, pods: 1, activeNodes: 1 }\nsolution:\n  app/api-0: n1\n"
	for path, body := range map[string]string{infraPath: infra, wlPath: wl, bpPath: bp} {
		if err := os.WriteFile(path, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
}
