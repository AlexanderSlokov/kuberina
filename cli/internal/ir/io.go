package ir

import (
	"bytes"
	"fmt"
	"os"

	"gopkg.in/yaml.v3"
)

// Write marshals a document to path, creating or truncating it.
//
// Example:
//
//	err := ir.Write("infra.yaml", infraDoc)
func Write(path string, doc any) error {
	body, err := yaml.Marshal(doc)
	if err != nil {
		return fmt.Errorf("serializing %s: %w", path, err)
	}
	if err := os.WriteFile(path, body, 0o644); err != nil {
		return fmt.Errorf("writing %s: %w", path, err)
	}
	return nil
}

// LoadInfrastructure reads and strictly validates a Kuberina IR v1 Infrastructure file.
//
// Example:
//
//	infra, err := ir.LoadInfrastructure("infra.yaml")
func LoadInfrastructure(path string) (*Infrastructure, error) {
	body, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("reading infrastructure %s: %w", path, err)
	}
	return ParseInfrastructure(body, path)
}

// ParseInfrastructure decodes and strictly validates an Infrastructure document.
//
// Example:
//
//	infra, err := ir.ParseInfrastructure(yamlBytes, "infra.yaml")
func ParseInfrastructure(body []byte, source string) (*Infrastructure, error) {
	var doc Infrastructure
	if err := decodeStrict(body, &doc, source); err != nil {
		return nil, err
	}
	if err := checkHeader(doc.APIVersion, doc.Kind, KindInfrastructure, source); err != nil {
		return nil, err
	}
	if err := reconcileNodeGPUDevices(&doc, source); err != nil {
		return nil, err
	}
	return &doc, nil
}

// LoadWorkloads reads and strictly validates a Kuberina IR v1 Workloads file.
//
// Example:
//
//	workloads, err := ir.LoadWorkloads("workloads.yaml")
func LoadWorkloads(path string) (*Workloads, error) {
	body, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("reading workloads %s: %w", path, err)
	}
	return ParseWorkloads(body, path)
}

// ParseWorkloads decodes and strictly validates a Workloads document.
//
// Example:
//
//	workloads, err := ir.ParseWorkloads(yamlBytes, "workloads.yaml")
func ParseWorkloads(body []byte, source string) (*Workloads, error) {
	var doc Workloads
	if err := decodeStrict(body, &doc, source); err != nil {
		return nil, err
	}
	if err := checkHeader(doc.APIVersion, doc.Kind, KindWorkloads, source); err != nil {
		return nil, err
	}
	if doc.Namespaces == nil {
		doc.Namespaces = map[string][]Pod{}
	}
	return &doc, nil
}

// LoadBlueprintDocument reads a Blueprint YAML file for verification without rejecting
// infeasible or partial blueprints.
//
// Example:
//
//	bp, err := ir.LoadBlueprintDocument("blueprint.yaml")
func LoadBlueprintDocument(path string) (*Blueprint, error) {
	body, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("reading blueprint: %w", err)
	}
	return ParseBlueprintDocument(body, path)
}

// ParseBlueprintDocument decodes and validates the schema header of a Blueprint document.
//
// Example:
//
//	bp, err := ir.ParseBlueprintDocument(yamlBytes, "blueprint.yaml")
func ParseBlueprintDocument(body []byte, source string) (*Blueprint, error) {
	var bp Blueprint
	if err := decodeStrict(body, &bp, source); err != nil {
		return nil, fmt.Errorf("parsing blueprint %s: %w", source, err)
	}
	if err := checkHeader(bp.APIVersion, bp.Kind, KindBlueprint, source); err != nil {
		return nil, err
	}
	if bp.Solution == nil {
		bp.Solution = map[string]string{}
	}
	return &bp, nil
}

// LoadBlueprint reads a blueprint for manifest rendering and refuses infeasible,
// partial, or inconsistent plans.
//
// Example:
//
//	bp, err := ir.LoadBlueprint("blueprint.yaml")
func LoadBlueprint(path string) (*Blueprint, error) {
	bp, err := LoadBlueprintDocument(path)
	if err != nil {
		return nil, err
	}
	if err := bp.checkRenderable(path); err != nil {
		return nil, err
	}
	return bp, nil
}

func decodeStrict(body []byte, dst any, source string) error {
	dec := yaml.NewDecoder(bytes.NewReader(body))
	dec.KnownFields(true)
	if err := dec.Decode(dst); err != nil {
		return fmt.Errorf("%s: %w", source, err)
	}
	return nil
}

func checkHeader(apiVersion, kind, expectedKind, source string) error {
	if apiVersion != "" && apiVersion != APIVersion {
		return fmt.Errorf(
			"%s: unsupported apiVersion %q; expected %q",
			source, apiVersion, APIVersion)
	}
	if kind != "" && kind != expectedKind {
		return fmt.Errorf("%s: expected kind %q, found %q", source, expectedKind, kind)
	}
	return nil
}

// reconcileNodeGPUDevices enforces ir-v1.md §2: when gpuDevices is set, an omitted
// allocatable.gpu defaults to gpuDevices and a mismatched value is an error.
func reconcileNodeGPUDevices(doc *Infrastructure, source string) error {
	for i := range doc.Nodes {
		node := &doc.Nodes[i]
		if node.GPUDevices < 0 {
			return fmt.Errorf("%s: node %q has gpuDevices %d; expected integer >= 1", source, node.Name, node.GPUDevices)
		}
		if node.GPUDevices == 0 {
			continue
		}
		if !node.Allocatable.Has(DimGPU) {
			node.Allocatable.GPU = float64(node.GPUDevices)
			node.Allocatable.MarkDeclared(DimGPU)
			continue
		}
		if node.Allocatable.GPU != float64(node.GPUDevices) {
			return fmt.Errorf(
				"%s: node %q has gpuDevices %d but allocatable.gpu %g; expected equal values or omitted allocatable.gpu",
				source, node.Name, node.GPUDevices, node.Allocatable.GPU)
		}
	}
	return nil
}

// checkRenderable rejects a blueprint that must not be rendered onto manifests.
func (b *Blueprint) checkRenderable(path string) error {
	if len(b.Solution) == 0 {
		return fmt.Errorf("%s: blueprint carries no placements", path)
	}
	if !b.Metadata.Feasible && b.Kind != "" {
		return fmt.Errorf(
			"%s: engine marked this blueprint infeasible; it was written for inspection and must not be rendered",
			path)
	}
	if len(b.Unplaced) > 0 {
		return fmt.Errorf(
			"%s: blueprint leaves %d Pod(s) unplaced (metadata.admission: %s); partial blueprints are for benchmarks and cannot be rendered to manifests",
			path, len(b.Unplaced), b.Metadata.Admission)
	}
	if b.Metadata.Pods != 0 && b.Metadata.Pods != len(b.Solution) {
		return fmt.Errorf(
			"%s: metadata.pods is %d but solution has %d entries; the file is truncated or edited",
			path, b.Metadata.Pods, len(b.Solution))
	}
	return nil
}
