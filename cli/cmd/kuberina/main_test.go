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
