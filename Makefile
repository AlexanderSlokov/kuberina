# Kuberina — component targets.
#
# Component target prefixes:
#   forge-*      Go frontend and linker, manifests <-> IR (forge/)
#   engine-*     Rust optimization engine (engine/)
#   inspector-*  Independent constraint validator + heatmap (inspector/)
#   bench-*      Testdata generation and formal proofs (bench/)
#   research-*   Python reference implementation of the 3-phase pipeline (research/)

# --- Forge (Go) ------------------------------------------------------------

# The only component that speaks Kubernetes. A CLI, never a controller: ADR-0001.
forge-build:
	go build -o bin/kuberina-forge ./forge/cmd/kuberina-forge

forge-test:
	go test ./forge/...

forge-lint:
	gofmt -l forge && go vet ./forge/...

# End-to-end: manifests -> IR -> blueprint -> pinned manifests.
forge-demo: forge-build engine-build
	./bin/kuberina-forge in \
		--out-infra /tmp/kuberina-demo-infra.yaml \
		--out-workloads /tmp/kuberina-demo-workloads.yaml \
		forge/testdata/manifests
	cd engine && cargo run --release -- \
		--infra /tmp/kuberina-demo-infra.yaml \
		--workloads /tmp/kuberina-demo-workloads.yaml \
		--out blueprint.yaml
	./bin/kuberina-forge out \
		--blueprint engine/blueprint.yaml \
		--out /tmp/kuberina-demo-planned \
		forge/testdata/manifests

# --- Engine (Rust) ---------------------------------------------------------

engine-build:
	cd engine && cargo build

engine-test:
	cd engine && cargo test

engine-clippy:
	cd engine && cargo clippy

engine-lint:
	cd engine && cargo clippy -- -D warnings && cargo fmt --check

engine-fmt:
	cd engine && cargo fmt

engine-homelab:
	cd engine && cargo run --release -- \
	--infra testdata/homelab_infra.yaml \
	--workloads testdata/homelab_workloads.yaml

engine-irina:
	cd engine && cargo run --release -- \
	--infra testdata/irina_infra.yaml \
	--workloads testdata/irina_workloads.yaml

engine-irina-headroom-20:
	cd engine && cargo run --release -- \
	--infra testdata/irina_infra.yaml \
	--workloads testdata/irina_workloads.yaml \
	--headroom 20

# --- Inspector (independent validator) -------------------------------------

# Re-reads infra/workloads/blueprint from scratch and re-checks every constraint.
# Shares no code with the engine — that independence is the point.
inspector-test:
	cd inspector && uv run --with pyyaml --with pytest pytest -q --doctest-modules ir_workloads.py affinity_check.py gpu_device_check.py admission_check.py tests

inspector-run:
	uv run --with pyyaml python inspector/inspector.py \
		--infra engine/testdata/irina_infra.yaml \
		--workloads engine/testdata/irina_workloads.yaml \
		--solution engine/blueprint.yaml \
		--output kuberina_dashboard.html

# --- Benchmarks ------------------------------------------------------------

# Writes into engine/testdata (cwd-relative output inside the generator).
bench-generate-testdata:
	cd engine && uv run --with pyyaml python ../bench/gen_irina_testdata.py

bench-build:
	go build -o bin/alibaba-tune-sequence ./bench/alibaba/cmd/alibaba-tune-sequence

bench-test:
	go test ./bench/alibaba/...
	cd bench && uv run --with pyyaml --with pytest pytest -q --doctest-modules gen_irina_testdata.py alibaba tests

bench-proof:
	uv run --with pyyaml python bench/mathematical_proof.py

# The reserve must match the one the solver was given, or the optimality bound is
# computed against a cluster the optimizer never saw. See #8.
bench-proof-headroom-20:
	uv run --with pyyaml python bench/mathematical_proof.py --headroom 20

# Alibaba cluster-trace-gpu-v2023 (issue #24). The trace is pinned to the commit the
# FGD simulator calibration used (docs/references/sessions/2026-10-31-*).
ALIBABA_TRACE_SHA := 3858992ca41bf92082e6d6522ddf0bebd14e838b
ALIBABA_TRACE_URL := https://raw.githubusercontent.com/alibaba/clusterdata/$(ALIBABA_TRACE_SHA)/cluster-trace-gpu-v2023/csv
ALIBABA_X1 := ../docs/plans/benchmarks/alibaba-gpu-v2023/x1-seed42

bench-alibaba-fetch:
	mkdir -p bench/alibaba/data
	for f in openb_node_list_gpu_node.csv openb_pod_list_default.csv; do \
		curl -sSfL -o bench/alibaba/data/$$f $(ALIBABA_TRACE_URL)/$$f || exit 1; \
	done

# Seed 42 IR from the three X-1 simulator logs (backlog X-2).
bench-alibaba-ir:
	cd bench && uv run --with pyyaml python -m alibaba.adapter \
		--nodes alibaba/data/openb_node_list_gpu_node.csv \
		--pods alibaba/data/openb_pod_list_default.csv \
		--log FGD=$(ALIBABA_X1)/06-FGD/simon.log.gz \
		--log BestFit=$(ALIBABA_X1)/05-BestFit/simon.log.gz \
		--log Random=$(ALIBABA_X1)/01-Random/simon.log.gz \
		--out alibaba/out/seed42

# --- Research (Python reference implementation) -----------------------------

research-homelab:
	cd research && $(MAKE) immediate_run

research-irina:
	cd research && $(MAKE) irina_stress

# Writes into research/testdata so the reference implementation runs on its own copy.
research-generate-testdata:
	cd research && uv run --with pyyaml python ../bench/gen_irina_testdata.py

# --- Pipelines -------------------------------------------------------------

# Every test suite in the repository, one command (AGENTS.md, Tests).
test: forge-test engine-test inspector-test bench-test paper-test

paper-figures:
	uv run --with matplotlib python docs/references/paper/build_figures.py

paper-test:
	uv run --with matplotlib --with pytest pytest -q docs/references/paper/test_paper_figures.py

full-pipeline: ## Generate testdata -> solve -> inspect -> prove
	@echo "=> Generating 8D testdata..."
	cd research && uv run python ../bench/gen_irina_testdata.py
	@echo "=> Running engine on generated testdata..."
	cd engine && cargo run --release -- \
		--infra ../research/testdata/irina_infra.yaml \
		--workloads ../research/testdata/irina_workloads.yaml \
		--out blueprint.yaml \
		--headroom 20
	@echo "=> Running inspector heatmap & validation..."
	uv run --with pyyaml python inspector/inspector.py \
		--infra research/testdata/irina_infra.yaml \
		--workloads research/testdata/irina_workloads.yaml \
		--solution engine/blueprint.yaml
	@echo "=> Running formal mathematical proof..."
	uv run --with pyyaml python bench/mathematical_proof.py
	@echo "=> Pipeline complete."

.PHONY: forge-build forge-test forge-lint forge-demo \
	engine-build engine-test engine-clippy engine-lint engine-fmt \
	engine-homelab engine-irina engine-irina-headroom-20 \
	inspector-test inspector-run bench-build bench-test bench-alibaba-fetch bench-alibaba-ir bench-generate-testdata bench-proof bench-proof-headroom-20 \
	paper-figures paper-test research-homelab research-irina research-generate-testdata full-pipeline test
