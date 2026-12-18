package main

import (
	"errors"
	"flag"
	"fmt"
	"io"

	"github.com/AlexanderSlokov/kuberina/cli/internal/convert"
	"github.com/AlexanderSlokov/kuberina/cli/internal/ir"
	"github.com/AlexanderSlokov/kuberina/cli/internal/k8s"
)

func runConvert(args []string, stdin io.Reader, stderr io.Writer) error {
	fs := flagSet("convert", stderr)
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
	reportWarnings(stderr, result.Warnings)
	return writeDocuments(stderr, result, *outInfra, *outWorkloads)
}

func convertSources(sources []k8s.Source, stdin io.Reader) (*convert.Result, error) {
	objects, err := k8s.Load(sources, stdin)
	if err != nil {
		return nil, err
	}
	return convert.Convert(objects)
}

func writeDocuments(stderr io.Writer, result *convert.Result, infraPath, workloadsPath string) error {
	fmt.Fprintln(stderr, "Kuberina converted manifests to IR v1:")
	if infraPath != "" {
		if err := ir.Write(infraPath, result.Infra); err != nil {
			return err
		}
		fmt.Fprintf(stderr, "  + %s  (%d nodes, %d DaemonSets)\n",
			infraPath, len(result.Infra.Nodes), len(result.Infra.DaemonSets))
	}
	if workloadsPath != "" {
		if err := ir.Write(workloadsPath, result.Workloads); err != nil {
			return err
		}
		fmt.Fprintf(stderr, "  + %s  (%d workloads across %d namespaces)\n",
			workloadsPath, countPods(result), len(result.Workloads.Namespaces))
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
func reportWarnings(stderr io.Writer, warnings []string) {
	if len(warnings) == 0 {
		return
	}
	fmt.Fprintf(stderr, "%d input item(s) could not be represented in Kuberina IR v1:\n", len(warnings))
	for _, w := range warnings {
		fmt.Fprintf(stderr, "  - %s\n", w)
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
