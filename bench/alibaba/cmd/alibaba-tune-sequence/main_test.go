package main

import (
	"bytes"
	"strings"
	"testing"
)

func TestBuildTunedSequenceStopsBeforeRatioLimit(t *testing.T) {
	// GODEBUG=randseednop=0 is set in go.mod / Makefile for deterministic legacy math/rand.
	raw := []tracePod{
		{name: "pod-b", numGpu: 1, gpuMilli: 600},
		{name: "pod-a", numGpu: 1, gpuMilli: 400},
	}
	seq := buildTunedSequence(raw, 1000, 42, 1.3)
	var total int64
	for _, p := range seq {
		total += p.totalMilli()
	}
	if total > 1300 {
		t.Fatalf("got totalMilli=%d; expected <= 1300", total)
	}
	if len(seq) < 2 {
		t.Fatalf("got len=%d; expected at least the 2 original pods", len(seq))
	}
}

func TestWriteSequenceCsvFormatsNamespaceAndRunningTotal(t *testing.T) {
	var buf bytes.Buffer
	seq := []tracePod{
		{name: "openb-pod-0001", numGpu: 1, gpuMilli: 400},
		{name: "openb-pod-0002", numGpu: 2, gpuMilli: 1000},
	}
	if err := writeSequenceCsv(&buf, seq); err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	lines := strings.Split(strings.TrimSpace(buf.String()), "\n")
	if len(lines) != 3 {
		t.Fatalf("got %d lines; expected 3", len(lines))
	}
	if lines[1] != "0,paib-gpu/openb-pod-0001,400" {
		t.Fatalf("got line[1]=%q", lines[1])
	}
	if lines[2] != "1,paib-gpu/openb-pod-0002,2400" {
		t.Fatalf("got line[2]=%q", lines[2])
	}
}
