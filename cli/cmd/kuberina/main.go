// Command kuberina is the user-facing CLI for Kuberina.
//
//	kuberina convert --out-infra infra.yaml --out-workloads workloads.yaml ./k8s
//	helm template ./chart | kuberina convert --out-workloads workloads.yaml -
//	kuberina render --blueprint blueprint.yaml --out ./planned ./k8s
//
// Kuberina runs offline on files and never connects to a live cluster. See
// docs/explanation/adr/0001-go-component-is-a-cli.md.
package main

import (
	"flag"
	"fmt"
	"io"
	"os"

	"github.com/AlexanderSlokov/kuberina/cli/internal/termstyle"
)

const usage = `kuberina — pre-deployment Pod placement planner for Kubernetes.

Usage:
  kuberina convert [flags] <source>...   convert Kubernetes manifests to Kuberina IR v1
  kuberina render  [flags] <source>...   write manifests with required nodeAffinity from a blueprint

Global flags:
  --no-color   disable ANSI color escape codes in terminal output

A source is a file, a directory, or "-" for standard input.

Run "kuberina convert -h" or "kuberina render -h" to see the flags of each command.
`

func main() {
	noColor, rest := stripGlobalNoColor(os.Args[1:])
	if len(rest) == 0 {
		fmt.Fprint(os.Stderr, usage)
		os.Exit(2)
	}
	if err := run(rest[0], rest[1:], noColor, os.Stdin, os.Stdout, os.Stderr); err != nil {
		style := termstyle.ForWriter(os.Stderr, noColor)
		fmt.Fprintf(os.Stderr, "%s %v\n", style.BoldRed("kuberina:"), err)
		os.Exit(1)
	}
}

func stripGlobalNoColor(args []string) (bool, []string) {
	if len(args) > 0 && (args[0] == "--no-color" || args[0] == "-no-color") {
		return true, args[1:]
	}
	return false, args
}

func run(command string, args []string, globalNoColor bool, stdin io.Reader, stdout, stderr io.Writer) error {
	switch command {
	case "convert":
		return runConvert(args, globalNoColor, stdin, stderr)
	case "render":
		return runRender(args, globalNoColor, stdin, stderr)
	case "-h", "--help", "help":
		fmt.Fprint(stdout, usage)
		return nil
	}
	return fmt.Errorf("unknown command %q; expected \"convert\" or \"render\"", command)
}

// flagSet builds a subcommand flag set with --no-color pre-registered.
func flagSet(name string, stderr io.Writer) (*flag.FlagSet, *bool) {
	fs := flag.NewFlagSet(name, flag.ContinueOnError)
	fs.SetOutput(stderr)
	noColor := fs.Bool("no-color", false, "disable ANSI color escape codes in terminal output")
	fs.Usage = func() {
		fmt.Fprintf(stderr, "Usage: kuberina %s [flags] <source>...\n\nFlags:\n", name)
		fs.PrintDefaults()
	}
	return fs, noColor
}
