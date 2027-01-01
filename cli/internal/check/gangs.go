package check

import (
	"fmt"
	"sort"
	"strings"

	"github.com/AlexanderSlokov/kuberina/cli/internal/ir"
)

// ResolvedGroup holds a validated gang definition with unrolled Pod identities.
type ResolvedGroup struct {
	Name         string
	PodIDs       []string
	MinMembers   int
	Colocate     bool
	NodeSelector map[string]string
}

type placedMember struct {
	podID    string
	nodeName string
}

// ResolveGroups resolves explicit groups and inline gang shorthands per ir-v1.md §3.2.
//
// Example:
//
//	resolved, err := check.ResolveGroups(pods, workloads.Groups)
func ResolveGroups(pods []UnrolledPod, groups []ir.Group) ([]ResolvedGroup, error) {
	declPods := indexDeclarationPods(pods)
	podMap := indexPodsByID(pods)
	explicitNames := make(map[string]struct{}, len(groups))
	podOwner := make(map[string]string)

	resolved, err := resolveExplicitGroups(groups, declPods, podMap, explicitNames, podOwner)
	if err != nil {
		return nil, err
	}
	inline, err := resolveInlineGroups(pods, explicitNames, podOwner)
	if err != nil {
		return nil, err
	}
	resolved = append(resolved, inline...)
	sort.Slice(resolved, func(i, j int) bool {
		return resolved[i].Name < resolved[j].Name
	})
	return resolved, nil
}

func indexDeclarationPods(pods []UnrolledPod) map[string][]string {
	declPods := make(map[string][]string)
	for _, pod := range pods {
		if pod.Declaration != "" {
			declPods[pod.Declaration] = append(declPods[pod.Declaration], pod.Identity)
		}
	}
	return declPods
}

func resolveExplicitGroups(
	groups []ir.Group, declPods map[string][]string,
	podMap map[string]UnrolledPod, explicitNames map[string]struct{}, podOwner map[string]string,
) ([]ResolvedGroup, error) {
	resolved := make([]ResolvedGroup, 0, len(groups))
	for i, group := range groups {
		one, err := resolveOneExplicitGroup(i, group, declPods, podMap, explicitNames, podOwner)
		if err != nil {
			return nil, err
		}
		resolved = append(resolved, one)
	}
	return resolved, nil
}

func resolveOneExplicitGroup(
	idx int, group ir.Group, declPods map[string][]string,
	podMap map[string]UnrolledPod, explicitNames map[string]struct{}, podOwner map[string]string,
) (ResolvedGroup, error) {
	if err := validateExplicitGroupIdentity(idx, group.Name, explicitNames); err != nil {
		return ResolvedGroup{}, err
	}
	podIDs, err := resolveClaimedMembers(group, declPods, podMap, podOwner)
	if err != nil {
		return ResolvedGroup{}, err
	}
	minMembers, err := resolveMinMembers(group.Name, group.MinMembers, len(podIDs))
	if err != nil {
		return ResolvedGroup{}, err
	}
	return ResolvedGroup{
		Name: group.Name, PodIDs: podIDs, MinMembers: minMembers,
		Colocate: group.Colocate, NodeSelector: group.NodeSelector,
	}, nil
}

func validateExplicitGroupIdentity(idx int, name string, explicitNames map[string]struct{}) error {
	if name == "" {
		return fmt.Errorf("group at index %d has empty name; expected a non-empty group name", idx)
	}
	if _, dup := explicitNames[name]; dup {
		return fmt.Errorf("group %q is declared more than once; expected unique group names", name)
	}
	explicitNames[name] = struct{}{}
	return nil
}

func resolveClaimedMembers(
	group ir.Group, declPods map[string][]string,
	podMap map[string]UnrolledPod, podOwner map[string]string,
) ([]string, error) {
	podIDs, err := resolveGroupMembers(group, declPods)
	if err != nil {
		return nil, err
	}
	if err := validateGroupNodeSelectors(group, podIDs, podMap); err != nil {
		return nil, err
	}
	if err := claimGroupPods(group.Name, podIDs, podOwner); err != nil {
		return nil, err
	}
	return podIDs, nil
}

func validateGroupNodeSelectors(group ir.Group, podIDs []string, podMap map[string]UnrolledPod) error {
	if len(group.NodeSelector) == 0 {
		return nil
	}
	keys := sortedSelectorKeys(group.NodeSelector)
	for _, id := range podIDs {
		if err := validatePodGroupSelector(group, podMap[id], keys); err != nil {
			return err
		}
	}
	return nil
}

func validatePodGroupSelector(group ir.Group, pod UnrolledPod, keys []string) error {
	for _, k := range keys {
		want := group.NodeSelector[k]
		got, has := pod.NodeSelector[k]
		if has && got != want {
			return fmt.Errorf(
				"Pod %q conflicts with group %q on nodeSelector %q: Pod has %q; expected %q",
				pod.Identity, group.Name, k, got, want,
			)
		}
	}
	return nil
}

func sortedSelectorKeys(selector map[string]string) []string {
	keys := make([]string, 0, len(selector))
	for k := range selector {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}

func resolveGroupMembers(group ir.Group, declPods map[string][]string) ([]string, error) {
	seen := make(map[string]struct{})
	var podIDs []string
	for _, member := range group.Members {
		ids, ok := declPods[member]
		if !ok {
			return nil, fmt.Errorf("group %q member %q matches no declaration; expected namespace/name", group.Name, member)
		}
		podIDs = appendUniquePods(podIDs, seen, ids)
	}
	if len(podIDs) == 0 {
		return nil, fmt.Errorf("group %q resolved to 0 Pods; expected at least 1 member in namespace/name", group.Name)
	}
	return podIDs, nil
}

func appendUniquePods(dest []string, seen map[string]struct{}, ids []string) []string {
	for _, id := range ids {
		if _, exists := seen[id]; exists {
			continue
		}
		seen[id] = struct{}{}
		dest = append(dest, id)
	}
	return dest
}

func claimGroupPods(groupName string, podIDs []string, podOwner map[string]string) error {
	for _, id := range podIDs {
		if prev, taken := podOwner[id]; taken {
			return fmt.Errorf(
				"Pod %q is claimed by both group %q and group %q; expected at most one group per Pod",
				id, prev, groupName)
		}
		podOwner[id] = groupName
	}
	return nil
}

func resolveMinMembers(groupName string, minMembers, memberCount int) (int, error) {
	if minMembers == 0 {
		return memberCount, nil
	}
	if minMembers < 0 || minMembers > memberCount {
		return 0, fmt.Errorf(
			"group %q has min_members %d; expected integer in 1..=%d",
			groupName, minMembers, memberCount)
	}
	return minMembers, nil
}

func resolveInlineGroups(
	pods []UnrolledPod, explicitNames map[string]struct{}, podOwner map[string]string,
) ([]ResolvedGroup, error) {
	inlineMembers := make(map[string][]string)
	for _, pod := range pods {
		if err := registerInlinePod(pod, explicitNames, podOwner, inlineMembers); err != nil {
			return nil, err
		}
	}
	return buildInlineResolvedGroups(inlineMembers), nil
}

func buildInlineResolvedGroups(inlineMembers map[string][]string) []ResolvedGroup {
	resolved := make([]ResolvedGroup, 0, len(inlineMembers))
	for name, podIDs := range inlineMembers {
		resolved = append(resolved, ResolvedGroup{Name: name, PodIDs: podIDs, MinMembers: len(podIDs)})
	}
	return resolved
}

func registerInlinePod(
	pod UnrolledPod, explicitNames map[string]struct{},
	podOwner map[string]string, inlineMembers map[string][]string,
) error {
	if pod.Gang == "" {
		return nil
	}
	if owner, owned := podOwner[pod.Identity]; owned {
		return validateInlineOwner(pod, owner)
	}
	// Explicit groups: wins over shorthand of the same name so defaults do not overwrite it.
	if _, shadowed := explicitNames[pod.Gang]; shadowed {
		return nil
	}
	podOwner[pod.Identity] = pod.Gang
	inlineMembers[pod.Gang] = append(inlineMembers[pod.Gang], pod.Identity)
	return nil
}

func validateInlineOwner(pod UnrolledPod, owner string) error {
	if owner == pod.Gang {
		return nil
	}
	return fmt.Errorf(
		"Pod %q is claimed by both group %q and inline gang %q; expected at most one group per Pod",
		pod.Identity, owner, pod.Gang)
}

// VerifyGangs checks min_members, colocate, and group nodeSelector rules per ir-v1.md §3.2.
//
// Example:
//
//	violations := check.VerifyGangs(groups, nodes, blueprint.Solution, blueprint.Metadata.Admission)
func VerifyGangs(
	groups []ResolvedGroup,
	nodes []EffectiveNode,
	solution map[string]string,
	admissionMode string,
) []string {
	nodeMap := indexNodesByName(nodes)
	var violations []string
	for _, group := range groups {
		violations = append(violations, verifySingleGroup(group, nodeMap, solution, admissionMode)...)
	}
	return violations
}

func verifySingleGroup(
	group ResolvedGroup,
	nodeMap map[string]EffectiveNode,
	solution map[string]string,
	admissionMode string,
) []string {
	placed := collectPlacedMembers(group.PodIDs, solution)
	var violations []string
	if msg := checkMinMembers(group, len(placed), admissionMode); msg != "" {
		violations = append(violations, msg)
	}
	if msg := checkColocate(group, placed); msg != "" {
		violations = append(violations, msg)
	}
	return append(violations, checkGroupNodeSelector(group, placed, nodeMap)...)
}

func collectPlacedMembers(podIDs []string, solution map[string]string) []placedMember {
	var placed []placedMember
	for _, id := range podIDs {
		if nodeName, ok := solution[id]; ok {
			placed = append(placed, placedMember{podID: id, nodeName: nodeName})
		}
	}
	return placed
}

func checkMinMembers(group ResolvedGroup, placedCount int, admissionMode string) string {
	if admissionMode == "" && placedCount < group.MinMembers {
		return fmt.Sprintf(
			"gang %q placed %d members; min_members requires at least %d",
			group.Name, placedCount, group.MinMembers)
	}
	if admissionMode != "" && placedCount > 0 && placedCount < group.MinMembers {
		return fmt.Sprintf(
			"gang %q placed %d members; min_members requires 0 or at least %d",
			group.Name, placedCount, group.MinMembers)
	}
	return ""
}

func checkColocate(group ResolvedGroup, placed []placedMember) string {
	if !group.Colocate {
		return ""
	}
	distinctNodes := distinctMemberNodes(placed)
	if len(distinctNodes) <= 1 {
		return ""
	}
	return fmt.Sprintf(
		"gang %q with colocate: true spans %d nodes (%s); expected 1 node",
		group.Name, len(distinctNodes), strings.Join(distinctNodes, ", "))
}

func distinctMemberNodes(placed []placedMember) []string {
	seen := make(map[string]struct{})
	var nodes []string
	for _, member := range placed {
		if _, exists := seen[member.nodeName]; exists {
			continue
		}
		seen[member.nodeName] = struct{}{}
		nodes = append(nodes, member.nodeName)
	}
	sort.Strings(nodes)
	return nodes
}

func checkGroupNodeSelector(
	group ResolvedGroup,
	placed []placedMember,
	nodeMap map[string]EffectiveNode,
) []string {
	if len(group.NodeSelector) == 0 {
		return nil
	}
	var violations []string
	for _, member := range placed {
		if msg := checkMemberNodeSelector(group, member, nodeMap); msg != "" {
			violations = append(violations, msg)
		}
	}
	return violations
}

func checkMemberNodeSelector(
	group ResolvedGroup,
	member placedMember,
	nodeMap map[string]EffectiveNode,
) string {
	node, exists := nodeMap[member.nodeName]
	if !exists {
		return ""
	}
	if labelsMatchSelector(node.Labels, group.NodeSelector) {
		return ""
	}
	return fmt.Sprintf(
		"gang %q Pod %q is on node %q, which does not match group nodeSelector",
		group.Name, member.podID, member.nodeName)
}
