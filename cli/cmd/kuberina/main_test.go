package main

import (
	"bytes"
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
	if err == nil || !strings.Contains(err.Error(), "expected \"convert\" or \"render\"") {
		t.Fatalf("got err=%v; expected unknown command error naming convert and render", err)
	}
}
