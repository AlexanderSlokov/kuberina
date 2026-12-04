// Command tune_sequence reproduces the pod arrival sequence of the FGD simulator
// (`hkust-adsl/kubernetes-scheduler-simulator`, `core.go:102` and `simulator.go:843,1121`)
// without running the 45-minute Kubernetes scheduling loop (backlog X-11).
//
// Run with `GODEBUG=randseednop=0` so Go 1.20+ uses the legacy Go 1.15 `math/rand`
// seeding declared in the simulator's `go.mod`.
package main

import (
	"encoding/csv"
	"flag"
	"fmt"
	"io"
	"math/rand"
	"os"
	"sort"
	"strconv"
)

const (
	podNamespace = "paib-gpu"
	milliPerGpu  = 1000
	defaultRatio = 1.3
)

type tracePod struct {
	name     string
	numGpu   int64
	gpuMilli int64
}

func (p tracePod) clampedMilli() int64 {
	if p.numGpu == 0 || p.gpuMilli <= 0 {
		return 0
	}
	if p.gpuMilli > milliPerGpu {
		return milliPerGpu
	}
	return p.gpuMilli
}

func (p tracePod) totalMilli() int64 {
	return p.numGpu * p.clampedMilli()
}

func main() {
	if err := run(os.Args[1:], os.Stdout); err != nil {
		fmt.Fprintf(os.Stderr, "tune_sequence: %v\n", err)
		os.Exit(1)
	}
}

func run(args []string, out io.Writer) error {
	fs := flag.NewFlagSet("tune_sequence", flag.ContinueOnError)
	nodesPath := fs.String("nodes", "", "path to openb_node_list_gpu_node.csv")
	podsPath := fs.String("pods", "", "path to openb_pod_list_default.csv")
	seed := fs.Int64("seed", 42, "simulator -tuneseed value")
	ratio := fs.Float64("ratio", defaultRatio, "simulator -tune ratio")
	if err := fs.Parse(args); err != nil {
		return err
	}
	if *nodesPath == "" || *podsPath == "" {
		return fmt.Errorf("got nodes=%q pods=%q; expected both --nodes and --pods", *nodesPath, *podsPath)
	}
	capMilli, err := readClusterGpuMilli(*nodesPath)
	if err != nil {
		return err
	}
	pods, err := readPodRows(*podsPath)
	if err != nil {
		return err
	}
	sequence := buildTunedSequence(pods, capMilli, *seed, *ratio)
	return writeSequenceCsv(out, sequence)
}

// buildTunedSequence applies the exact RNG draw order of `Simulate` in `core.go:102`:
// sort by name, seed `math/rand`, draw one debug `rand.Int()`, shuffle, and append
// `-tuned-<i>` clones until adding `cand.clampedMilli()` would exceed `ratio * capMilli`.
//
// Example:
//
//	seq := buildTunedSequence(pods, 6212000, 42, 1.3)
func buildTunedSequence(raw []tracePod, capMilli int64, seed int64, ratio float64) []tracePod {
	sorted := make([]tracePod, len(raw))
	copy(sorted, raw)
	sort.Slice(sorted, func(i, j int) bool { return sorted[i].name < sorted[j].name })

	pods := make([]tracePod, len(sorted))
	copy(pods, sorted)

	rand.Seed(seed)
	// WHY discard one Int(): `log.Debugf(..., rand.Int())` in `core.go:103` evaluates
	// its argument before checking the log level, advancing the global PRNG by one step.
	_ = rand.Int()
	rand.Shuffle(len(pods), func(i, j int) { pods[i], pods[j] = pods[j], pods[i] })

	var totalMilli int64
	for _, p := range pods {
		totalMilli += p.totalMilli()
	}
	return appendTunedClones(pods, sorted, totalMilli, capMilli, ratio)
}

func appendTunedClones(
	pods []tracePod,
	sorted []tracePod,
	totalMilli int64,
	capMilli int64,
	ratio float64,
) []tracePod {
	limit := ratio * float64(capMilli)
	for i := 0; ; i++ {
		cand := sorted[rand.Intn(len(sorted))]
		cand.name = fmt.Sprintf("%s-tuned-%d", cand.name, i)
		// WHY clampedMilli (per-device) in the stop test and totalMilli in the sum:
		// `simulator.go:1130` tests `podTotalMilliGpuReq + podRes.MilliGpu > limit`
		// and line 1133 adds `podRes.TotalMilliGpu()`. Matching upstream is mandatory.
		if float64(totalMilli+cand.clampedMilli()) > limit {
			return pods
		}
		totalMilli += cand.totalMilli()
		pods = append(pods, cand)
	}
}

func readClusterGpuMilli(path string) (int64, error) {
	rows, header, err := readCsvFile(path)
	if err != nil {
		return 0, err
	}
	gpuCol, ok := header["gpu"]
	if !ok {
		return 0, fmt.Errorf("%s lacks column \"gpu\"; expected header with gpu", path)
	}
	var totalGpus int64
	for _, row := range rows {
		g, err := strconv.ParseInt(row[gpuCol], 10, 64)
		if err != nil {
			return 0, fmt.Errorf("invalid gpu count %q in %s: expected integer", row[gpuCol], path)
		}
		totalGpus += g
	}
	return totalGpus * milliPerGpu, nil
}

func readPodRows(path string) ([]tracePod, error) {
	rows, header, err := readCsvFile(path)
	if err != nil {
		return nil, err
	}
	nameCol, ok1 := header["name"]
	numCol, ok2 := header["num_gpu"]
	milliCol, ok3 := header["gpu_milli"]
	if !ok1 || !ok2 || !ok3 {
		return nil, fmt.Errorf("%s lacks required columns; expected name, num_gpu, gpu_milli", path)
	}
	pods := make([]tracePod, 0, len(rows))
	for _, row := range rows {
		ng, err := strconv.ParseInt(row[numCol], 10, 64)
		if err != nil {
			return nil, fmt.Errorf("invalid num_gpu %q: expected integer", row[numCol])
		}
		gm, err := strconv.ParseInt(row[milliCol], 10, 64)
		if err != nil {
			return nil, fmt.Errorf("invalid gpu_milli %q: expected integer", row[milliCol])
		}
		pods = append(pods, tracePod{name: row[nameCol], numGpu: ng, gpuMilli: gm})
	}
	return pods, nil
}

func readCsvFile(path string) ([][]string, map[string]int, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, nil, err
	}
	defer f.Close()
	all, err := csv.NewReader(f).ReadAll()
	if err != nil || len(all) == 0 {
		return nil, nil, fmt.Errorf("cannot read CSV %s: %v", path, err)
	}
	header := make(map[string]int, len(all[0]))
	for i, col := range all[0] {
		header[col] = i
	}
	return all[1:], header, nil
}

func writeSequenceCsv(out io.Writer, sequence []tracePod) error {
	w := csv.NewWriter(out)
	if err := w.Write([]string{"index", "pod", "arrived_gpu_milli"}); err != nil {
		return err
	}
	var arrived int64
	for idx, p := range sequence {
		arrived += p.totalMilli()
		record := []string{
			strconv.Itoa(idx),
			fmt.Sprintf("%s/%s", podNamespace, p.name),
			strconv.FormatInt(arrived, 10),
		}
		if err := w.Write(record); err != nil {
			return err
		}
	}
	w.Flush()
	return w.Error()
}
