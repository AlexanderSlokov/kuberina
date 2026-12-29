package ir

import (
	"fmt"

	"github.com/AlexanderSlokov/kuberina/cli/internal/quantity"
	"gopkg.in/yaml.v3"
)

// UnmarshalYAML decodes an IR v1 resource block with Kubernetes quantity support,
// strict key checking, and presence tracking for omitted vs zero dimensions.
//
// Example:
//
//	var r ir.Resources
//	err := yaml.Unmarshal([]byte("cpu: 2500m\nram: 16Gi\ngpu: 0\n"), &r)
func (r *Resources) UnmarshalYAML(node *yaml.Node) error {
	if node.Kind == 0 || node.Tag == "!!null" {
		*r = Resources{}
		return nil
	}
	if node.Kind != yaml.MappingNode {
		return fmt.Errorf("resource block has kind %v; expected a YAML mapping", node.Kind)
	}
	*r = Resources{}
	for i := 0; i+1 < len(node.Content); i += 2 {
		key := node.Content[i].Value
		val := node.Content[i+1]
		if err := r.decodeField(key, val); err != nil {
			return err
		}
	}
	return nil
}

func (r *Resources) decodeField(key string, val *yaml.Node) error {
	switch key {
	case "cpu":
		return r.decodeScalar(DimCPU, &r.CPU, quantity.CPU, val)
	case "ram":
		return r.decodeScalar(DimRAM, &r.RAM, quantity.IRMemory, val)
	case "gpu":
		return r.decodeScalar(DimGPU, &r.GPU, quantity.CPU, val)
	case "storage":
		return r.decodeScalar(DimStorage, &r.Storage, quantity.IRMemory, val)
	case "disk":
		return r.decodeDisk(val)
	case "network":
		return r.decodeNetwork(val)
	}
	return fmt.Errorf("unknown resource field %q; expected cpu, ram, gpu, storage, disk, or network", key)
}

func (r *Resources) decodeScalar(
	dim Dimension,
	dst *float64,
	parse func(string) (float64, error),
	val *yaml.Node,
) error {
	if val.Kind == 0 || val.Tag == "!!null" {
		return nil
	}
	if val.Kind != yaml.ScalarNode {
		return fmt.Errorf("resource field %q has kind %v; expected a number or quantity string", DimensionNames[dim], val.Kind)
	}
	parsed, err := parse(val.Value)
	if err != nil {
		return err
	}
	*dst = parsed
	r.MarkDeclared(dim)
	return nil
}

func (r *Resources) decodeDisk(val *yaml.Node) error {
	if val.Kind == 0 || val.Tag == "!!null" {
		return nil
	}
	if val.Kind != yaml.MappingNode {
		return fmt.Errorf("disk block has kind %v; expected a mapping with read and write", val.Kind)
	}
	var disk DiskIO
	for i := 0; i+1 < len(val.Content); i += 2 {
		if err := r.decodeDiskEntry(&disk, val.Content[i].Value, val.Content[i+1]); err != nil {
			return err
		}
	}
	r.Disk = &disk
	return nil
}

func (r *Resources) decodeDiskEntry(disk *DiskIO, key string, val *yaml.Node) error {
	switch key {
	case "read":
		return r.decodeScalar(DimDiskRead, &disk.Read, quantity.IRThroughput, val)
	case "write":
		return r.decodeScalar(DimDiskWrite, &disk.Write, quantity.IRThroughput, val)
	}
	return fmt.Errorf("unknown disk field %q; expected read or write", key)
}

func (r *Resources) decodeNetwork(val *yaml.Node) error {
	if val.Kind == 0 || val.Tag == "!!null" {
		return nil
	}
	if val.Kind != yaml.MappingNode {
		return fmt.Errorf("network block has kind %v; expected a mapping with in and out", val.Kind)
	}
	var netIO NetworkIO
	for i := 0; i+1 < len(val.Content); i += 2 {
		if err := r.decodeNetworkEntry(&netIO, val.Content[i].Value, val.Content[i+1]); err != nil {
			return err
		}
	}
	r.Network = &netIO
	return nil
}

func (r *Resources) decodeNetworkEntry(netIO *NetworkIO, key string, val *yaml.Node) error {
	switch key {
	case "in":
		return r.decodeScalar(DimNetIn, &netIO.In, quantity.IRThroughput, val)
	case "out":
		return r.decodeScalar(DimNetOut, &netIO.Out, quantity.IRThroughput, val)
	}
	return fmt.Errorf("unknown network field %q; expected in or out", key)
}
