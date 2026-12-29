package check

// CountAffinityViolations counts unmet affinity entries and co-located
// anti-affinity pairs with Kubernetes semantics (ir-v1.md §3.1.1).
//
// Example:
//
//	violations := check.CountAffinityViolations(pods, blueprint.Solution)
func CountAffinityViolations(pods []UnrolledPod, solution map[string]string) int {
	return countUnmetAffinity(pods, solution) + countColocatedAntiAffinity(pods, solution)
}

func countUnmetAffinity(pods []UnrolledPod, solution map[string]string) int {
	unmet := 0
	for _, pod := range pods {
		node, placed := solution[pod.Identity]
		if !placed {
			continue
		}
		for _, entry := range pod.Affinity {
			if isAffinityEntryUnmet(node, entry, solution) {
				unmet++
			}
		}
	}
	return unmet
}

func isAffinityEntryUnmet(node string, entry []string, solution map[string]string) bool {
	anyTargetPlaced := false
	for _, target := range entry {
		targetNode, ok := solution[target]
		if !ok {
			continue
		}
		anyTargetPlaced = true
		if targetNode == node {
			return false
		}
	}
	return anyTargetPlaced
}

type podPair struct {
	first  string
	second string
}

func countColocatedAntiAffinity(pods []UnrolledPod, solution map[string]string) int {
	pairs := make(map[podPair]struct{})
	for _, pod := range pods {
		node, placed := solution[pod.Identity]
		if !placed {
			continue
		}
		for _, target := range pod.AntiAffinity {
			if solution[target] == node {
				pairs[orderedPair(pod.Identity, target)] = struct{}{}
			}
		}
	}
	return len(pairs)
}

func orderedPair(a, b string) podPair {
	if a <= b {
		return podPair{first: a, second: b}
	}
	return podPair{first: b, second: a}
}
