package main

import (
	"errors"
	"flag"
	"fmt"
	"io"
	"strconv"

	"github.com/AlexanderSlokov/kuberina/cli/internal/solve"
	"github.com/AlexanderSlokov/kuberina/cli/internal/termstyle"
)

type optionalFloat struct {
	set   bool
	value float64
}

func (f *optionalFloat) String() string {
	if !f.set {
		return ""
	}
	return strconv.FormatFloat(f.value, 'f', -1, 64)
}

func (f *optionalFloat) Set(raw string) error {
	v, err := strconv.ParseFloat(raw, 64)
	if err != nil {
		return fmt.Errorf("invalid headroom %q; expected a number in [0, 100)", raw)
	}
	f.set = true
	f.value = v
	return nil
}

func runSolve(args []string, globalNoColor bool, stdout, stderr io.Writer) error {
	opts, err := parseSolveFlags(args, globalNoColor, stderr)
	if err != nil {
		if errors.Is(err, flag.ErrHelp) {
			return nil
		}
		return err
	}
	enginePath, err := solve.DefaultLocateEngine(opts.EnginePath)
	if err != nil {
		return err
	}
	style := termstyle.ForWriter(stdout, opts.NoColor)
	return mapSolveExit(solve.Execute(opts, enginePath, solve.ExecRunner{}, stdout, stderr, style))
}

func mapSolveExit(code int, err error) error {
	if err != nil {
		return exitError{code: code, err: err}
	}
	if code != 0 {
		return exitError{code: code}
	}
	return nil
}

type solveFlagTargets struct {
	infra        *string
	workloads    *string
	out          *string
	engine       *string
	admission    *string
	packMemoryBy *string
	noGA         *bool
	noRepair     *bool
	htmlOut      *string
	headroom     optionalFloat
}

func parseSolveFlags(args []string, globalNoColor bool, stderr io.Writer) (solve.Options, error) {
	fs, subNoColor := flagSet("solve", stderr)
	targets := registerSolveFlags(fs)
	if err := fs.Parse(args); err != nil {
		return solve.Options{}, err
	}
	if *targets.infra == "" || *targets.workloads == "" {
		return solve.Options{}, errors.New("missing required flag: pass both --infra and --workloads")
	}
	if err := validateOptionalPackMemoryBy(*targets.packMemoryBy); err != nil {
		return solve.Options{}, err
	}
	return buildSolveOptions(targets, globalNoColor || *subNoColor), nil
}

func registerSolveFlags(fs *flag.FlagSet) *solveFlagTargets {
	targets := &solveFlagTargets{
		infra:        fs.String("infra", "", "path to the Infrastructure YAML file (required)"),
		workloads:    fs.String("workloads", "", "path to the Workloads YAML file (required)"),
		out:          fs.String("out", "blueprint.yaml", "output path for the Blueprint YAML file"),
		engine:       fs.String("engine", "", "path to the kuberina-engine executable"),
		admission:    fs.String("admission", "", "allow unplaced Pods: in-order or free"),
		packMemoryBy: fs.String("pack-memory-by", "", "memory target for packing: request, usage-p99, usage-peak, or limit"),
		noGA:         fs.Bool("no-ga", false, "stop after Phase 1 and skip the genetic algorithm"),
		noRepair:     fs.Bool("no-repair", false, "run in-order admission without moving placed Pods"),
		htmlOut:      fs.String("html", "", "optional output path for the HTML utilization heatmap"),
	}
	fs.Var(&targets.headroom, "headroom", "keep this percentage of node capacity free in [0, 100) for cluster growth; does not prevent out-of-memory (OOM) kills")
	return targets
}

func buildSolveOptions(targets *solveFlagTargets, noColor bool) solve.Options {
	opts := solve.Options{
		InfraPath: *targets.infra, WorkloadsPath: *targets.workloads, OutPath: *targets.out,
		EnginePath: *targets.engine, Admission: *targets.admission, PackMemoryBy: *targets.packMemoryBy,
		NoGA: *targets.noGA, NoRepair: *targets.noRepair, NoColor: noColor, HTMLPath: *targets.htmlOut,
	}
	if targets.headroom.set {
		opts.Headroom = &targets.headroom.value
	}
	return opts
}
