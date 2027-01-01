"""Tests for the MSC Irina workloads generator: IR v1 shape and constraint placement."""

from gen_irina_testdata import (
    AFFINITY_CHAINS,
    ANTI_AFFINITY_CROSS,
    SERVICES,
    generate_infra,
    generate_workloads,
)


def declarations(workloads):
    """Map `namespace/name` to its declaration dict."""
    return {
        f"{ns}/{decl['name']}": decl
        for ns, decls in workloads["namespaces"].items()
        for decl in decls
    }


def key_of(service):
    """The `namespace/name` key of a service by its name."""
    namespace = next(s[1] for s in SERVICES if s[0] == service)
    return f"{namespace}/{service}"


WORKLOADS = generate_workloads()
DECLS = declarations(WORKLOADS)


def test_document_has_only_ir_v1_top_level_keys():
    # Regression for #26: a top-level `pods:` list held every constraint, and the
    # solver never read it.
    assert set(WORKLOADS) <= {"apiVersion", "kind", "namespaces", "groups"}


def test_only_spread_services_repel_their_own_replicas():
    # Regression: the spread filter read column 7 (disk read), which is non-zero for
    # every service, so all 49 services were spread instead of the flagged ones.
    for service in SERVICES:
        key = f"{service[1]}/{service[0]}"
        repels_itself = key in DECLS[key].get("antiAffinity", [])
        assert repels_itself == service[12], key


def test_cross_tier_pairs_are_declaration_level_anti_affinity():
    for svc_a, svc_b in ANTI_AFFINITY_CROSS:
        assert key_of(svc_b) in DECLS[key_of(svc_a)]["antiAffinity"]


def test_each_chain_link_is_an_affinity_rule_toward_the_next_service():
    for chain in AFFINITY_CHAINS:
        for src, dst in zip(chain, chain[1:]):
            assert key_of(dst) in DECLS[key_of(src)]["affinity"]


def test_every_target_names_a_declaration_in_the_document():
    for decl in DECLS.values():
        for target in decl.get("affinity", []) + decl.get("antiAffinity", []):
            assert target in DECLS, target


def test_documents_carry_ir_v1_headers():
    infra = generate_infra()
    assert infra["apiVersion"] == "kuberina.io/v1"
    assert infra["kind"] == "Infrastructure"
    assert WORKLOADS["apiVersion"] == "kuberina.io/v1"
    assert WORKLOADS["kind"] == "Workloads"


def test_every_group_member_names_a_valid_declaration():
    groups = WORKLOADS.get("groups", [])
    assert len(groups) >= 4
    for group in groups:
        assert group["members"], group["name"]
        for member in group["members"]:
            assert member in DECLS, f"{group['name']} unknown member {member}"


def test_groups_cover_gpu_colocate_and_tight_all_or_nothing_patterns():
    by_name = {g["name"]: g for g in WORKLOADS["groups"]}

    gpu_gang = by_name["training-gpu-gang"]
    assert gpu_gang["colocate"] is False
    assert gpu_gang["nodeSelector"] == {"gpu": "nvidia-a100"}
    assert gpu_gang["min_members"] == DECLS["ai/training-worker"]["replicas"] == 16

    for medium_name in ("ab-test-gang", "feature-flags-gang"):
        medium = by_name[medium_name]
        assert medium["colocate"] is True
        member_decl = DECLS[medium["members"][0]]
        assert medium["min_members"] == member_decl["replicas"]

    tight = by_name["tight-all-or-nothing"]
    assert tight["colocate"] is True
    assert tight["nodeSelector"] == {"tier": "standard"}
    assert tight["min_members"] == DECLS["workers/tight-batch-worker"]["replicas"] == 8
