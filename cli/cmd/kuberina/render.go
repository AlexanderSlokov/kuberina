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

const divider = "─────────────────────────────────────────────────────────────────────────────"

func reportRendered(
	stderr io.Writer,
	outDir string,
	rendered []render.Rendered,
	placements map[string]render.Placement,
) {
	fmt.Fprintln(stderr, "Kuberina added required nodeAffinity to the planned workloads:")
	fmt.Fprint(stderr, render.Summarize(placements))
	fmt.Fprintf(stderr, "\n%s\n\nWrote %d manifest file(s) to: %s\n\n", divider, len(rendered), outDir)
	fmt.Fprintf(stderr, "No cluster was modified. To deploy, examine the files and run:\n    kubectl apply -f %q\n", outDir)
}
