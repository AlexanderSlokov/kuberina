package main

import (
	"errors"
	"flag"
	"fmt"
	"io"

	"github.com/AlexanderSlokov/kuberina/cli/internal/ir"
	"github.com/AlexanderSlokov/kuberina/cli/internal/k8s"
	"github.com/AlexanderSlokov/kuberina/cli/internal/render"
)

func runRender(args []string, stdin io.Reader, stderr io.Writer) error {
	fs := flagSet("render", stderr)
	blueprint := fs.String("blueprint", "", "path to the approved Blueprint YAML file (required)")
	outDir := fs.String("out", "", "output directory for rendered Kubernetes manifests (required)")
	if err := fs.Parse(args); err != nil {
		if errors.Is(err, flag.ErrHelp) {
			return nil
		}
		return err
	}
	if *blueprint == "" || *outDir == "" {
		return errors.New("missing required flag: pass both --blueprint and --out")
	}
	sources, err := sourcesFrom(fs.Args())
	if err != nil {
		return err
	}
	return renderManifests(*blueprint, *outDir, sources, stdin, stderr)
}

func renderManifests(
	blueprintPath, outDir string,
	sources []k8s.Source,
	stdin io.Reader,
	stderr io.Writer,
) error {
	bp, err := ir.LoadBlueprint(blueprintPath)
	if err != nil {
		return err
	}
	docs, err := k8s.LoadDocuments(sources, stdin)
	if err != nil {
		return err
	}
	placements, err := render.Link(bp, k8s.Objects(docs))
	if err != nil {
		return err
	}
	rendered, err := render.Render(docs, placements)
	if err != nil {
		return err
	}
	if err := render.WriteAll(outDir, rendered); err != nil {
		return err
	}
	reportRendered(stderr, outDir, rendered, placements)
	return nil
}

func reportRendered(
	stderr io.Writer,
	outDir string,
	rendered []render.Rendered,
	placements map[string]render.Placement,
) {
	fmt.Fprintf(stderr, "wrote %d manifest file(s) to %s\n", len(rendered), outDir)
	fmt.Fprint(stderr, render.Summarize(placements))
	fmt.Fprint(stderr,
		"\nEach workload now has a required nodeAffinity on kubernetes.io/hostname.\n"+
			"Examine the output files, then deploy them with kubectl.\n")
}
