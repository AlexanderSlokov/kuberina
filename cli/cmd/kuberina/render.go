package main

import (
	"errors"
	"flag"
	"fmt"
	"io"
	"sort"
	"strings"

	"github.com/AlexanderSlokov/kuberina/cli/internal/ir"
	"github.com/AlexanderSlokov/kuberina/cli/internal/k8s"
	"github.com/AlexanderSlokov/kuberina/cli/internal/render"
	"github.com/AlexanderSlokov/kuberina/cli/internal/termstyle"
)

const divider = "─────────────────────────────────────────────────────────────────────────────"

func runRender(args []string, globalNoColor bool, stdin io.Reader, stderr io.Writer) error {
	fs, subNoColor := flagSet("render", stderr)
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
	style := termstyle.ForWriter(stderr, globalNoColor || *subNoColor)
	return renderManifests(*blueprint, *outDir, sources, stdin, stderr, style)
}

func renderManifests(
	blueprintPath, outDir string,
	sources []k8s.Source,
	stdin io.Reader,
	stderr io.Writer,
	style termstyle.Palette,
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
	reportRendered(stderr, outDir, rendered, placements, style)
	return nil
}

func reportRendered(
	stderr io.Writer,
	outDir string,
	rendered []render.Rendered,
	placements map[string]render.Placement,
	style termstyle.Palette,
) {
	fmt.Fprintln(stderr, "Kuberina added required nodeAffinity to the planned workloads:")
	printPlacementLines(stderr, placements, style)
	fmt.Fprintf(stderr, "\n%s\n\nWrote %d manifest file(s) to: %s\n\n",
		style.Dim(divider), len(rendered), style.Cyan(outDir))
	cmd := style.Bold(fmt.Sprintf("kubectl apply -f %q", outDir))
	fmt.Fprintf(stderr, "No cluster was modified. To deploy, examine the files and run:\n    %s\n", cmd)
}

func printPlacementLines(stderr io.Writer, placements map[string]render.Placement, style termstyle.Palette) {
	identities := make([]string, 0, len(placements))
	for id := range placements {
		identities = append(identities, id)
	}
	sort.Strings(identities)
	tilde := style.Yellow("~")
	for _, id := range identities {
		p := placements[id]
		meta := style.Dim(fmt.Sprintf("(%d replica(s))", p.Replicas))
		fmt.Fprintf(stderr, "  %s %s  -> %s %s\n",
			tilde, style.Bold(id), strings.Join(p.Nodes, ", "), meta)
	}
}
