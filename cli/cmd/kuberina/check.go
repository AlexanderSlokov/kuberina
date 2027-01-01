package main

import (
	"errors"
	"flag"
	"io"

	"github.com/AlexanderSlokov/kuberina/cli/internal/check"
	"github.com/AlexanderSlokov/kuberina/cli/internal/termstyle"
)

func runCheck(args []string, globalNoColor bool, stdout, stderr io.Writer) error {
	fs, subNoColor := flagSet("check", stderr)
	infra := fs.String("infra", "", "path to the Infrastructure YAML file (required)")
	workloads := fs.String("workloads", "", "path to the Workloads YAML file (required)")
	blueprint := fs.String("blueprint", "", "path to the Blueprint YAML file (required)")
	packMemoryBy := fs.String("pack-memory-by", "", "memory target for verification: request, usage-p99, usage-peak, or limit")
	htmlOut := fs.String("html", "", "optional output path for the HTML utilization heatmap")
	if err := fs.Parse(args); err != nil {
		if errors.Is(err, flag.ErrHelp) {
			return nil
		}
		return err
	}
	if *infra == "" || *workloads == "" || *blueprint == "" {
		return errors.New("missing required flag: pass --infra, --workloads, and --blueprint")
	}
	if err := validateOptionalPackMemoryBy(*packMemoryBy); err != nil {
		return err
	}
	style := termstyle.ForWriter(stdout, globalNoColor || *subNoColor)
	opts := check.CheckOptions{PackMemoryBy: *packMemoryBy}
	return checkAndReport(*infra, *workloads, *blueprint, *htmlOut, opts, stdout, style)
}

func validateOptionalPackMemoryBy(mode string) error {
	if mode == "" {
		return nil
	}
	return check.ValidatePackMemoryBy(mode)
}

func checkAndReport(
	infraPath, workloadsPath, blueprintPath, htmlPath string,
	opts check.CheckOptions,
	stdout io.Writer,
	style termstyle.Palette,
) error {
	report, err := check.EvaluateFilesWithOptions(infraPath, workloadsPath, blueprintPath, opts)
	if err != nil {
		return err
	}
	if htmlPath != "" {
		if err := check.WriteHTML(htmlPath, report); err != nil {
			return err
		}
	}
	check.FormatReport(stdout, report, htmlPath, style)
	if report.HasHardViolations() {
		return errors.New("blueprint failed constraint check")
	}
	return nil
}
