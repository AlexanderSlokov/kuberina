package check

import (
	"encoding/binary"
	"fmt"
	"math"
	"sort"

	"github.com/AlexanderSlokov/kuberina/cli/internal/ir"
)

const milliPerDevice = 1000

// DeviceShape states how many GPU devices a Pod needs and how many milli-GPU on each.
type DeviceShape struct {
	Devices int
	Milli   int
}

// PodDeviceShape returns the per-device GPU shape of pod, or ok=false when it uses no GPU.
//
// Example:
//
//	shape, ok, err := check.PodDeviceShape(pod)
func PodDeviceShape(pod UnrolledPod) (DeviceShape, bool, error) {
	if pod.HasGPUMilli {
		return DeviceShape{Devices: pod.GPUDevices, Milli: pod.GPUMilli}, true, nil
	}
	gpu := pod.Requests[ir.DimGPU]
	if gpu <= 0 {
		return DeviceShape{}, false, nil
	}
	if gpu != math.Trunc(gpu) {
		return DeviceShape{}, false, fmt.Errorf(
			"Pod %q requests gpu %g without gpuMilli on a node with gpuDevices; expected whole devices or gpuMilli",
			pod.Identity, gpu)
	}
	return DeviceShape{Devices: int(gpu), Milli: milliPerDevice}, true, nil
}

// FitsOnDevices reports whether every GPU shape fits on distinct devices of a node
// using an exhaustive memoized depth-first search (ir-v1.md §3.4).
//
// Example:
//
//	fits := check.FitsOnDevices(1, []check.DeviceShape{{Devices: 1, Milli: 600}, {Devices: 1, Milli: 400}})
func FitsOnDevices(deviceCount int, shapes []DeviceShape) bool {
	ordered := sortShapesDesc(shapes)
	totalMilli := 0
	for _, s := range ordered {
		totalMilli += s.Devices * s.Milli
	}
	if totalMilli > deviceCount*milliPerDevice {
		return false
	}
	free := make([]int, deviceCount)
	for i := range free {
		free[i] = milliPerDevice
	}
	memo := make(map[string]bool)
	return searchDevices(ordered, 0, free, memo)
}

// DeviceViolations returns the names of nodes with gpuDevices whose assigned Pods
// cannot fit device by device.
//
// Example:
//
//	badNodes, err := check.DeviceViolations(nodes, pods, blueprint.Solution)
func DeviceViolations(nodes []EffectiveNode, pods []UnrolledPod, solution map[string]string) ([]string, error) {
	shapesByNode, err := groupShapesByNode(pods, solution)
	if err != nil {
		return nil, err
	}
	var bad []string
	for _, node := range nodes {
		if node.GPUDevices == 0 {
			continue
		}
		if !FitsOnDevices(node.GPUDevices, shapesByNode[node.Name]) {
			bad = append(bad, node.Name)
		}
	}
	return bad, nil
}

func groupShapesByNode(pods []UnrolledPod, solution map[string]string) (map[string][]DeviceShape, error) {
	grouped := make(map[string][]DeviceShape)
	for _, pod := range pods {
		nodeName, placed := solution[pod.Identity]
		if !placed {
			continue
		}
		shape, usesGPU, err := PodDeviceShape(pod)
		if err != nil {
			return nil, err
		}
		if usesGPU {
			grouped[nodeName] = append(grouped[nodeName], shape)
		}
	}
	return grouped, nil
}

func sortShapesDesc(shapes []DeviceShape) []DeviceShape {
	ordered := append([]DeviceShape(nil), shapes...)
	sort.Slice(ordered, func(i, j int) bool {
		if ordered[i].Milli != ordered[j].Milli {
			return ordered[i].Milli > ordered[j].Milli
		}
		return ordered[i].Devices > ordered[j].Devices
	})
	return ordered
}

func searchDevices(shapes []DeviceShape, idx int, free []int, memo map[string]bool) bool {
	if idx == len(shapes) {
		return true
	}
	key := encodeDeviceState(idx, free)
	if cached, ok := memo[key]; ok {
		return cached
	}
	nextStates := distinctNextStates(free, shapes[idx])
	for _, nextFree := range nextStates {
		if searchDevices(shapes, idx+1, nextFree, memo) {
			memo[key] = true
			return true
		}
	}
	memo[key] = false
	return false
}

func distinctNextStates(free []int, shape DeviceShape) [][]int {
	roomy := make([]int, 0, len(free))
	for i, room := range free {
		if room >= shape.Milli {
			roomy = append(roomy, i)
		}
	}
	if len(roomy) < shape.Devices {
		return nil
	}
	seen := make(map[string]struct{})
	var states [][]int
	chosen := make([]int, shape.Devices)
	collectCombinations(roomy, 0, 0, chosen, func(pick []int) {
		after := applyPick(free, pick, shape.Milli)
		k := encodeDeviceState(0, after)
		if _, dup := seen[k]; !dup {
			seen[k] = struct{}{}
			states = append(states, after)
		}
	})
	return states
}

func collectCombinations(pool []int, start, depth int, chosen []int, visit func([]int)) {
	if depth == len(chosen) {
		visit(chosen)
		return
	}
	limit := len(pool) - (len(chosen) - depth)
	for i := start; i <= limit; i++ {
		chosen[depth] = pool[i]
		collectCombinations(pool, i+1, depth+1, chosen, visit)
	}
}

func applyPick(free, pick []int, milli int) []int {
	after := append([]int(nil), free...)
	for _, idx := range pick {
		after[idx] -= milli
	}
	sort.Ints(after)
	return after
}

func encodeDeviceState(idx int, free []int) string {
	buf := make([]byte, 2+2*len(free))
	binary.LittleEndian.PutUint16(buf[0:2], uint16(idx))
	for i, v := range free {
		binary.LittleEndian.PutUint16(buf[2+2*i:4+2*i], uint16(v))
	}
	return string(buf)
}
