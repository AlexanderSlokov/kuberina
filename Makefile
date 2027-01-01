# Kuberina — component targets.
#
# Component target prefixes:
#   cli-*        Unified user-facing Go CLI (cli/)
#   engine-*     Rust optimization engine (engine/)
#   bench-*      Testdata generation and formal proofs (bench/)
#   research-*   Python reference implementation of the 3-phase pipeline (research/)

# --- CLI (Go) --------------------------------------------------------------

# The single user-facing CLI. Runs offline on files, never as a controller: ADR-0001.
cli-build:
	go build -o bin/kuberina ./cli/cmd/kuberina

cli-test:
	go test ./cli/...

cli-lint:
	test -z "$$(gofmt -l cli)" && go vet ./cli/...

# End-to-end: manifests -> IR -> solve (+ automatic check) -> rendered manifests.
cli-demo: cli-build engine-build
	./bin/kuberina convert \
		--out-infra /tmp/kuberina-demo-infra.yaml \
		--out-workloads /tmp/kuberina-demo-workloads.yaml \
		cli/testdata/manifests
	./bin/kuberina solve \
		--engine engine/target/debug/kuberina-engine \
		--infra /tmp/kuberina-demo-infra.yaml \
		--workloads /tmp/kuberina-demo-workloads.yaml \
		--out /tmp/kuberina-demo-blueprint.yaml
	./bin/kuberina render \
		--blueprint /tmp/kuberina-demo-blueprint.yaml \
		--out /tmp/kuberina-demo-planned \
		cli/testdata/manifests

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

cli-check-irina: cli-build
	./bin/kuberina check \
		--infra engine/testdata/irina_infra.yaml \
		--workloads engine/testdata/irina_workloads.yaml \
		--blueprint engine/blueprint.yaml \
		--html kuberina_dashboard.html

# --- Benchmarks ------------------------------------------------------------

# Writes into engine/testdata (cwd-relative output inside the generator).
bench-generate-testdata:
	cd engine && uv run --with pyyaml python ../bench/gen_irina_testdata.py

bench-build:
	go build -o bin/alibaba-tune-sequence ./bench/alibaba/cmd/alibaba-tune-sequence

bench-test:
	go test ./bench/alibaba/...
	cd bench && uv run --with pyyaml --with ortools --with pytest pytest -q --doctest-modules gen_irina_testdata.py ir_workloads.py alibaba cpsat tests

bench-cpsat-smoke: cli-build
	cd bench && uv run --with pyyaml --with ortools python -m cpsat.cli solve \
		--infra ../engine/testdata/homelab_infra.yaml \
		--workloads ../engine/testdata/homelab_workloads.yaml \
		--out /tmp/kuberina-cpsat-homelab-blueprint.yaml \
		--mode monolithic --time-limit 10 --kuberina ../bin/kuberina
	cd bench && uv run --with pyyaml --with ortools python -m cpsat.cli solve \
		--infra ../engine/testdata/gpu_devices_infra.yaml \
		--workloads ../engine/testdata/gpu_devices_workloads.yaml \
		--out /tmp/kuberina-cpsat-gpu-blueprint.yaml \
		--mode monolithic --admission free --time-limit 10 --kuberina ../bin/kuberina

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
test: cli-test engine-test bench-test paper-test

paper-figures:
	uv run --with matplotlib python docs/references/paper/build_figures.py

paper-test:
	uv run --with matplotlib --with pytest pytest -q docs/references/paper/test_paper_figures.py

full-pipeline: cli-build ## Generate testdata -> solve -> check -> prove
	@echo "=> Generating 8D testdata..."
	cd research && uv run python ../bench/gen_irina_testdata.py
	@echo "=> Running engine on generated testdata..."
	cd engine && cargo run --release -- \
		--infra ../research/testdata/irina_infra.yaml \
		--workloads ../research/testdata/irina_workloads.yaml \
		--out blueprint.yaml \
		--headroom 20
	@echo "=> Running independent Go check and heatmap..."
	./bin/kuberina check \
		--infra research/testdata/irina_infra.yaml \
		--workloads research/testdata/irina_workloads.yaml \
		--blueprint engine/blueprint.yaml \
		--html kuberina_dashboard.html
	@echo "=> Running formal mathematical proof..."
	uv run --with pyyaml python bench/mathematical_proof.py --headroom 20
	@echo "=> Pipeline complete."

.PHONY: cli-build cli-test cli-lint cli-demo cli-check-irina \
	engine-build engine-test engine-clippy engine-lint engine-fmt \
	engine-homelab engine-irina engine-irina-headroom-20 \
	bench-build bench-test bench-cpsat-smoke bench-alibaba-fetch bench-alibaba-ir bench-generate-testdata bench-proof bench-proof-headroom-20 \
	paper-figures paper-test research-homelab research-irina research-generate-testdata full-pipeline test
