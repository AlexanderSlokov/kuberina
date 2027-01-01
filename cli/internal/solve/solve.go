package solve

import (
	"errors"
	"fmt"
	"io"
	"os/exec"
	"strconv"

	"github.com/AlexanderSlokov/kuberina/cli/internal/check"
	"github.com/AlexanderSlokov/kuberina/cli/internal/termstyle"
)

// EngineRunner executes kuberina-engine and returns its process exit code.
type EngineRunner interface {
	Run(enginePath string, args []string, stdout, stderr io.Writer) (int, error)
}

// ExecRunner invokes kuberina-engine as a local subprocess.
type ExecRunner struct{}

// Run executes enginePath with args and forwards stdout and stderr streams.
//
// Example:
//
//	code, err := solve.ExecRunner{}.Run("/usr/local/bin/kuberina-engine", args, os.Stdout, os.Stderr)
func (ExecRunner) Run(enginePath string, args []string, stdout, stderr io.Writer) (int, error) {
	cmd := exec.Command(enginePath, args...)
	cmd.Stdout = stdout
	cmd.Stderr = stderr
	err := cmd.Run()
	if err == nil {
		return 0, nil
	}
	var exitErr *exec.ExitError
	if errors.As(err, &exitErr) {
		return exitErr.ExitCode(), nil
	}
	return 1, fmt.Errorf("executing %s: %w", enginePath, err)
}

// Options configures one kuberina solve invocation.
type Options struct {
	InfraPath     string
	WorkloadsPath string
	OutPath       string
	EnginePath    string
	Headroom      *float64
	Admission     string
	PackMemoryBy  string
	NoGA          bool
	NoRepair      bool
	NoColor       bool
	HTMLPath      string
}

// BuildEngineArgs constructs the CLI argument list passed to kuberina-engine.
//
// Example:
//
//	args := solve.BuildEngineArgs(solve.Options{InfraPath: "i.yaml", WorkloadsPath: "w.yaml", OutPath: "blueprint.yaml"})
func BuildEngineArgs(opts Options) []string {
	args := []string{
		"--infra", opts.InfraPath,
		"--workloads", opts.WorkloadsPath,
		"--out", opts.OutPath,
	}
	if opts.Headroom != nil {
		args = append(args, "--headroom", strconv.FormatFloat(*opts.Headroom, 'f', -1, 64))
	}
	if opts.Admission != "" {
		args = append(args, "--admission", opts.Admission)
	}
	if opts.PackMemoryBy != "" {
		args = append(args, "--pack-memory-by", opts.PackMemoryBy)
	}
	if opts.NoGA {
		args = append(args, "--no-ga")
	}
	if opts.NoRepair {
		args = append(args, "--no-repair")
	}
	if opts.NoColor {
		args = append(args, "--no-color")
	}
	return args
}

// Execute runs kuberina-engine and then independently checks the generated blueprint.
//
// Returns exit code 0 when feasible and verified, 2 when reserve is not met and
// verified, or 1 when engine fails or independent verification finds hard violations.
//
// Example:
//
//	code, err := solve.Execute(opts, enginePath, solve.ExecRunner{}, os.Stdout, os.Stderr, palette)
func Execute(
	opts Options,
	enginePath string,
	runner EngineRunner,
	stdout, stderr io.Writer,
	style termstyle.Palette,
) (int, error) {
	if err := validateSolveOptions(opts); err != nil {
		return 1, err
	}
	exitCode, err := runner.Run(enginePath, BuildEngineArgs(opts), stdout, stderr)
	if err != nil {
		return 1, err
	}
	if exitCode == 1 {
		return 1, errors.New("kuberina-engine reported an infeasible placement or input error")
	}
	if err := verifyOutput(opts, stdout, style); err != nil {
		return 1, err
	}
	return exitCode, nil
}

func validateSolveOptions(opts Options) error {
	if opts.PackMemoryBy == "" {
		return nil
	}
	return check.ValidatePackMemoryBy(opts.PackMemoryBy)
}

func verifyOutput(opts Options, stdout io.Writer, style termstyle.Palette) error {
	report, err := check.EvaluateFilesWithOptions(
		opts.InfraPath,
		opts.WorkloadsPath,
		opts.OutPath,
		check.CheckOptions{PackMemoryBy: opts.PackMemoryBy},
	)
	if err != nil {
		return fmt.Errorf("independent check failed to read output: %w", err)
	}
	if opts.HTMLPath != "" {
		if err := check.WriteHTML(opts.HTMLPath, report); err != nil {
			return err
		}
	}
	fmt.Fprintln(stdout)
	check.FormatReport(stdout, report, opts.HTMLPath, style)
	if report.HasHardViolations() {
		return errors.New("independent check detected hard constraint violations in blueprint")
	}
	return nil
}
