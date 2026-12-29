package main

import (
	"errors"
	"flag"
	"fmt"
	"io"

	"github.com/AlexanderSlokov/kuberina/cli/internal/convert"
	"github.com/AlexanderSlokov/kuberina/cli/internal/ir"
	"github.com/AlexanderSlokov/kuberina/cli/internal/k8s"
	"github.com/AlexanderSlokov/kuberina/cli/internal/termstyle"
)

func runConvert(args []string, globalNoColor bool, stdin io.Reader, stderr io.Writer) error {
	fs, subNoColor := flagSet("convert", stderr)
	outInfra := fs.String("out-infra", "", "output file path for the Infrastructure YAML document")
	outWorkloads := fs.String("out-workloads", "", "output file path for the Workloads YAML document")
	if err := fs.Parse(args); err != nil {
		if errors.Is(err, flag.ErrHelp) {
			return nil
		}
		return err
	}
	if *outInfra == "" && *outWorkloads == "" {
		return errors.New("missing output flag: pass --out-infra, --out-workloads, or both")
	}
	sources, err := sourcesFrom(fs.Args())
	if err != nil {
		return err
	}
	result, err := convertSources(sources, stdin)
	if err != nil {
		return err
	}
	style := termstyle.ForWriter(stderr, globalNoColor || *subNoColor)
	reportWarnings(stderr, result.Warnings, style)
	return writeDocuments(stderr, result, *outInfra, *outWorkloads, style)
}

func convertSources(sources []k8s.Source, stdin io.Reader) (*convert.Result, error) {
	objects, err := k8s.Load(sources, stdin)
	if err != nil {
		return nil, err
	}
	return convert.Convert(objects)
}

func writeDocuments(
	stderr io.Writer,
	result *convert.Result,
	infraPath, workloadsPath string,
	style termstyle.Palette,
) error {
	fmt.Fprintln(stderr, "Kuberina converted manifests to IR v1:")
	plus := style.Green("+")
	if infraPath != "" {
		if err := ir.Write(infraPath, result.Infra); err != nil {
			return err
		}
		summary := style.Dim(fmt.Sprintf("(%d nodes, %d DaemonSets)", len(result.Infra.Nodes), len(result.Infra.DaemonSets)))
		fmt.Fprintf(stderr, "  %s %s  %s\n", plus, style.Cyan(infraPath), summary)
	}
	if workloadsPath != "" {
		if err := ir.Write(workloadsPath, result.Workloads); err != nil {
			return err
		}
		summary := style.Dim(fmt.Sprintf("(%d workloads across %d namespaces)", countPods(result), len(result.Workloads.Namespaces)))
		fmt.Fprintf(stderr, "  %s %s  %s\n", plus, style.Cyan(workloadsPath), summary)
	}
	return nil
}

func countPods(result *convert.Result) int {
	total := 0
	for _, pods := range result.Workloads.Namespaces {
		total += len(pods)
	}
	return total
}

// reportWarnings writes conversion warnings to stderr so unsupported fields are never dropped silently.
func reportWarnings(stderr io.Writer, warnings []string, style termstyle.Palette) {
	if len(warnings) == 0 {
		return
	}
	fmt.Fprintf(stderr, "%s %d input item(s) could not be represented in Kuberina IR v1:\n",
		style.Yellow("Warnings:"), len(warnings))
	for _, w := range warnings {
		fmt.Fprintf(stderr, "  %s %s\n", style.Yellow("~"), w)
	}
}

func sourcesFrom(args []string) ([]k8s.Source, error) {
	if len(args) == 0 {
		return nil, errors.New("missing input source: pass a file, a directory, or \"-\" for standard input")
	}
	sources := make([]k8s.Source, 0, len(args))
	for _, a := range args {
		sources = append(sources, k8s.Source(a))
	}
	return sources, nil
}
