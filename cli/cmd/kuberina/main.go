// Command kuberina is the user-facing CLI for Kuberina.
//
//	kuberina convert --out-infra infra.yaml --out-workloads workloads.yaml ./k8s
//	helm template ./chart | kuberina convert --out-workloads workloads.yaml -
//	kuberina solve --infra infra.yaml --workloads workloads.yaml --out blueprint.yaml
//	kuberina check --infra infra.yaml --workloads workloads.yaml --blueprint blueprint.yaml
//	kuberina render --blueprint blueprint.yaml --out ./planned ./k8s
//
// Kuberina runs offline on files and never connects to a live cluster. See
// docs/explanation/adr/0001-go-component-is-a-cli.md.
package main

import (
	"errors"
	"flag"
	"fmt"
	"io"
	"os"

	"github.com/AlexanderSlokov/kuberina/cli/internal/termstyle"
)

// Version is the semantic version of the kuberina CLI (overridable via -ldflags).
var Version = "0.5.0"

type exitError struct {
	code int
	err  error
}

func (e exitError) Error() string {
	if e.err == nil {
		return ""
	}
	return e.err.Error()
}

const usage = `kuberina — pre-deployment Pod placement planner for Kubernetes.

Usage:
  kuberina convert [flags] <source>...   convert Kubernetes manifests to Kuberina IR v1
  kuberina solve   [flags]               run kuberina-engine and verify the resulting blueprint
  kuberina check   [flags]               independently verify a blueprint against IR v1 inputs
  kuberina render  [flags] <source>...   write manifests with required nodeAffinity from a blueprint
  kuberina version                       print the kuberina version

Global flags:
  --no-color   disable ANSI color escape codes in terminal output
  --version    print the kuberina version

A source is a file, a directory, or "-" for standard input.

Run "kuberina <command> -h" to see the flags of each command.
`

func main() {
	noColor, rest := stripGlobalNoColor(os.Args[1:])
	if len(rest) == 0 {
		fmt.Fprint(os.Stderr, usage)
		os.Exit(2)
	}
	if err := run(rest[0], rest[1:], noColor, os.Stdin, os.Stdout, os.Stderr); err != nil {
		handleError(err, noColor)
	}
}

func handleError(err error, noColor bool) {
	code := 1
	msg := err.Error()
	var ee exitError
	if errors.As(err, &ee) {
		code = ee.code
		msg = ee.Error()
	}
	if msg != "" {
		style := termstyle.ForWriter(os.Stderr, noColor)
		fmt.Fprintf(os.Stderr, "%s %s\n", style.BoldRed("kuberina:"), msg)
	}
	os.Exit(code)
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
	case "solve":
		return runSolve(args, globalNoColor, stdout, stderr)
	case "check":
		return runCheck(args, globalNoColor, stdout, stderr)
	case "render":
		return runRender(args, globalNoColor, stdin, stderr)
	case "version", "--version", "-v":
		fmt.Fprintf(stdout, "kuberina %s\n", Version)
		return nil
	case "-h", "--help", "help":
		fmt.Fprint(stdout, usage)
		return nil
	}
	return fmt.Errorf("unknown command %q; expected \"convert\", \"solve\", \"check\", \"render\", or \"version\"", command)
}

// flagSet builds a subcommand flag set with --no-color pre-registered.
func flagSet(name string, stderr io.Writer) (*flag.FlagSet, *bool) {
	fs := flag.NewFlagSet(name, flag.ContinueOnError)
	fs.SetOutput(stderr)
	noColor := fs.Bool("no-color", false, "disable ANSI color escape codes in terminal output")
	fs.Usage = func() {
		fmt.Fprintf(stderr, "Usage: kuberina %s [flags]\n\nFlags:\n", name)
		fs.PrintDefaults()
	}
	return fs, noColor
}
