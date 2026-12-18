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
)

const usage = `kuberina — pre-deployment Pod placement planner for Kubernetes.

Usage:
  kuberina convert [flags] <source>...   convert Kubernetes manifests to Kuberina IR v1
  kuberina render  [flags] <source>...   write manifests with required nodeAffinity from a blueprint

A source is a file, a directory, or "-" for standard input.

Run "kuberina convert -h" or "kuberina render -h" to see the flags of each command.
`

func main() {
	if len(os.Args) < 2 {
		fmt.Fprint(os.Stderr, usage)
		os.Exit(2)
	}
	if err := run(os.Args[1], os.Args[2:], os.Stdin, os.Stdout, os.Stderr); err != nil {
		fmt.Fprintf(os.Stderr, "kuberina: %v\n", err)
		os.Exit(1)
	}
}

func run(command string, args []string, stdin io.Reader, stdout, stderr io.Writer) error {
	switch command {
	case "convert":
		return runConvert(args, stdin, stderr)
	case "render":
		return runRender(args, stdin, stderr)
	case "-h", "--help", "help":
		fmt.Fprint(stdout, usage)
		return nil
	}
	return fmt.Errorf("unknown command %q; expected \"convert\" or \"render\"", command)
}

// flagSet builds a subcommand flag set that writes usage text to stderr.
func flagSet(name string, stderr io.Writer) *flag.FlagSet {
	fs := flag.NewFlagSet(name, flag.ContinueOnError)
	fs.SetOutput(stderr)
	fs.Usage = func() {
		fmt.Fprintf(stderr, "Usage: kuberina %s [flags] <source>...\n\nFlags:\n", name)
		fs.PrintDefaults()
	}
	return fs
}
