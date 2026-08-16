.PHONY: infrastructure-static infrastructure-ci infrastructure-plan infrastructure-apply infrastructure-verify-publication

infrastructure-static:
	@/bin/sh scripts/ci-gate.sh static

infrastructure-ci:
	@/bin/sh scripts/ci-gate.sh provider

infrastructure-plan:
	@case "$(INTENT)" in bootstrap|outputs-only|dns-publish|edge-replace) ;; *) echo 'INTENT must be bootstrap, outputs-only, dns-publish, or edge-replace' >&2; exit 64;; esac
	@/bin/sh scripts/plan-reviewed.sh "$(INTENT)"

infrastructure-apply:
	@case "$(INTENT)" in bootstrap|outputs-only|dns-publish|edge-replace) ;; *) echo 'INTENT must be bootstrap, outputs-only, dns-publish, or edge-replace' >&2; exit 64;; esac
	@/bin/sh scripts/apply-reviewed.sh "$(INTENT)"

infrastructure-verify-publication:
	@/bin/sh scripts/apply-reviewed.sh verify-publication
