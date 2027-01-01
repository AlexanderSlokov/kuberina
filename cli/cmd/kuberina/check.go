package main

import (
	"errors"
	"flag"
	"io"

	"github.com/AlexanderSlokov/kuberina/cli/internal/check"
	"github.com/AlexanderSlokov/kuberina/cli/internal/termstyle"
)

type checkRequest struct {
	infra     string
	workloads string
	blueprint string
	htmlOut   string
	noColor   bool
	opts      check.CheckOptions
}

func runCheck(args []string, globalNoColor bool, stdout, stderr io.Writer) error {
	req, err := parseCheckFlags(args, globalNoColor, stderr)
	if err != nil {
		if errors.Is(err, flag.ErrHelp) {
			return nil
		}
		return err
	}
	style := termstyle.ForWriter(stdout, req.noColor)
	return checkAndReport(req.infra, req.workloads, req.blueprint, req.htmlOut, req.opts, stdout, style)
}

func parseCheckFlags(args []string, globalNoColor bool, stderr io.Writer) (checkRequest, error) {
	fs, subNoColor := flagSet("check", stderr)
	infra := fs.String("infra", "", "path to the Infrastructure YAML file (required)")
	workloads := fs.String("workloads", "", "path to the Workloads YAML file (required)")
	blueprint := fs.String("blueprint", "", "path to the Blueprint YAML file (required)")
	packMemoryBy := fs.String("pack-memory-by", "", "memory target for verification: request, usage-p99, usage-peak, or limit")
	htmlOut := fs.String("html", "", "optional output path for the HTML utilization heatmap")
	if err := fs.Parse(args); err != nil {
		return checkRequest{}, err
	}
	if err := validateCheckInputs(*infra, *workloads, *blueprint, *packMemoryBy); err != nil {
		return checkRequest{}, err
	}
	return checkRequest{
		infra: *infra, workloads: *workloads, blueprint: *blueprint, htmlOut: *htmlOut,
		noColor: globalNoColor || *subNoColor, opts: check.CheckOptions{PackMemoryBy: *packMemoryBy},
	}, nil
}

func validateCheckInputs(infra, workloads, blueprint, packMemoryBy string) error {
	if infra == "" || workloads == "" || blueprint == "" {
		return errors.New("missing required flag: pass --infra, --workloads, and --blueprint")
	}
	return validateOptionalPackMemoryBy(packMemoryBy)
}

func validateOptionalPackMemoryBy(mode string) error {
	if mode == "" {
		return nil
	}
	return check.ValidatePackMemoryBy(mode)
}

func checkAndReport(
	infraPath, workloadsPath, blueprintPath, htmlPath string,
	opts check.CheckOptions, stdout io.Writer, style termstyle.Palette,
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
