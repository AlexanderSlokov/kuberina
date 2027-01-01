package check

import (
	"fmt"
	"io"
	"strings"

	"github.com/AlexanderSlokov/kuberina/cli/internal/ir"
	"github.com/AlexanderSlokov/kuberina/cli/internal/termstyle"
)

const reportDivider = "─────────────────────────────────────────────────────────────────────────────"

// FormatReport writes a concise Terraform-style ASD-STE100 verification summary to w.
//
// Example:
//
//	check.FormatReport(os.Stdout, report, "", termstyle.ForWriter(os.Stdout, false))
func FormatReport(w io.Writer, r *Report, htmlPath string, style termstyle.Palette) {
	fmt.Fprintln(w, "Kuberina checked the blueprint:")
	printSummaryLine(w, r, style)
	printGPUAllocation(w, r, style)
	printHardViolations(w, r, style)
	printSoftWarnings(w, r, style)
	printFooter(w, r, htmlPath, style)
}

func printSummaryLine(w io.Writer, r *Report, style termstyle.Palette) {
	if r.AdmissionMode != "" {
		fmt.Fprintf(w, "  %s %d %s placed, %d unplaced (admission: %s), %d of %d %s used.\n",
			style.Green("+"),
			r.PlacedPods, plural(r.PlacedPods, "Pod", "Pods"),
			r.UnplacedPods, r.AdmissionMode,
			r.ActiveNodes, r.TotalNodes, plural(r.TotalNodes, "node", "nodes"))
		return
	}
	fmt.Fprintf(w, "  %s %d %s placed on %d of %d %s.\n",
		style.Green("+"),
		r.PlacedPods, plural(r.PlacedPods, "Pod", "Pods"),
		r.ActiveNodes, r.TotalNodes, plural(r.TotalNodes, "node", "nodes"))
}

func printGPUAllocation(w io.Writer, r *Report, style termstyle.Palette) {
	if r.AdmissionMode == "" || r.GPUCapacity <= 0 {
		return
	}
	pct := 100.0 * r.GPUPlaced / r.GPUCapacity
	fmt.Fprintf(w, "  %s %.2f of %.0f GPUs (%.2f%%)\n",
		style.Bold("GPU Allocation:"), r.GPUPlaced, r.GPUCapacity, pct)
}

func printHardViolations(w io.Writer, r *Report, style termstyle.Palette) {
	bang := style.BoldRed("!")
	printCapacityOverflows(w, r.CapacityOverflow, bang, style)
	if r.SelectorViolations > 0 {
		fmt.Fprintf(w, "  %s %s: %d %s matched no eligible node\n",
			bang, style.Bold("nodeSelector"), r.SelectorViolations, plural(r.SelectorViolations, "Pod", "Pods"))
	}
	if len(r.GPUDeviceViolations) > 0 {
		fmt.Fprintf(w, "  %s %s: %d %s exceeded per-device GPU capacity (%s)\n",
			bang, style.Bold("gpuDevices"), len(r.GPUDeviceViolations),
			plural(len(r.GPUDeviceViolations), "node", "nodes"),
			strings.Join(r.GPUDeviceViolations, ", "))
	}
	if r.UnassignedPods > 0 {
		fmt.Fprintf(w, "  %s %s: %d %s assigned to an unknown node\n",
			bang, style.Bold("Unassigned Pods"), r.UnassignedPods, plural(r.UnassignedPods, "Pod", "Pods"))
	}
	printAccountingAndOrder(w, r, bang, style)
}

func printCapacityOverflows(w io.Writer, over ir.Vector8D, bang string, style termstyle.Palette) {
	for d := ir.Dimension(0); d < ir.DimCount; d++ {
		if over[d] > floatTolerance {
			fmt.Fprintf(w, "  %s %s: %.2f over capacity\n",
				bang, style.Bold(ir.DimensionNames[d]), over[d])
		}
	}
}

func printAccountingAndOrder(w io.Writer, r *Report, bang string, style termstyle.Palette) {
	if len(r.PlacementProblems) > 0 {
		fmt.Fprintf(w, "  %s %s: %d accounting %s\n",
			bang, style.Bold("Placement"), len(r.PlacementProblems),
			plural(len(r.PlacementProblems), "error", "errors"))
		for _, p := range r.PlacementProblems {
			fmt.Fprintf(w, "      %s %s\n", bang, p)
		}
	}
	if len(r.InOrderViolations) > 0 {
		fmt.Fprintf(w, "  %s %s: %d %s broken\n",
			bang, style.Bold("In-order admission"), len(r.InOrderViolations),
			plural(len(r.InOrderViolations), "rule", "rules"))
		for _, v := range r.InOrderViolations {
			fmt.Fprintf(w, "      %s %s could take the place of %s\n", bang, v.Unplaced, v.Later)
		}
	}
	printGangViolations(w, r.GangViolations, bang, style)
}

func printGangViolations(w io.Writer, violations []string, bang string, style termstyle.Palette) {
	if len(violations) == 0 {
		return
	}
	fmt.Fprintf(w, "  %s %s: %d %s\n",
		bang, style.Bold("Pod groups"), len(violations),
		plural(len(violations), "violation", "violations"))
	for _, msg := range violations {
		fmt.Fprintf(w, "      %s %s\n", bang, msg)
	}
}

func printSoftWarnings(w io.Writer, r *Report, style termstyle.Palette) {
	if r.AffinityViolations > 0 {
		fmt.Fprintf(w, "  %s %d soft affinity %s unmet %s.\n",
			style.Yellow("Warnings:"), r.AffinityViolations,
			plural(r.AffinityViolations, "rule", "rules"),
			style.Dim("(preferences only)"))
	}
	printTopologySpreads(w, r.TopologySpreads, style)
	printMemoryWarnings(w, r, style)
}

func printMemoryWarnings(w io.Writer, r *Report, style termstyle.Palette) {
	for _, msg := range r.MemoryWarnings {
		fmt.Fprintf(w, "  %s\n", style.Yellow(msg))
	}
	if len(r.OvercommittedNodes) > 0 {
		fmt.Fprintf(w, "  %s %d %s memory limits above allocatable RAM (%s)\n",
			style.Yellow("Memory overcommit:"),
			len(r.OvercommittedNodes),
			plural(len(r.OvercommittedNodes), "node has", "nodes have"),
			strings.Join(r.OvercommittedNodes, ", "))
	}
}

func printTopologySpreads(w io.Writer, spreads []TopologySpreadGroup, style termstyle.Palette) {
	for _, g := range spreads {
		label := style.Bold("Topology spread:")
		if g.Penalty > 0 {
			label = style.Yellow("Topology spread:")
		}
		fmt.Fprintf(w, "  %s %s (%s) actual skew %d, maxSkew %d\n",
			label, g.Declaration, g.TopologyKey, g.ActualSkew, g.MaxSkew)
	}
}

func printFooter(w io.Writer, r *Report, htmlPath string, style termstyle.Palette) {
	fmt.Fprintf(w, "\n%s\n\n", style.Dim(reportDivider))
	if r.HasHardViolations() {
		fmt.Fprintf(w, "%s hard constraint violations found.\n", style.BoldRed("Check failed:"))
	} else {
		fmt.Fprintf(w, "%s 0 hard constraint violations.\n", style.BoldGreen("Check passed:"))
	}
	if htmlPath != "" {
		fmt.Fprintf(w, "Saved utilization heatmap to: %s\n", style.Cyan(htmlPath))
	}
}

func plural(count int, singular, many string) string {
	if count == 1 {
		return singular
	}
	return many
}
