"""Checks of the weekly image rescan (rescan-images.yml).

Reads the file as plain text (no YAML library in CI), matching lines by regex.
"""
import re

from helpers import ROOT

TEXT = (ROOT / ".github/workflows/rescan-images.yml").read_text()


def scan_step(action):
    """The one step that uses action, up to the next step."""
    [step] = [s for s in re.split(r"^      - name: ", TEXT, flags=re.M) if f"uses: {action}@" in s]
    return step


# Trivy doesn't know the dhi.io images' OS: it skips their packages and reports
# 0 findings. Grype reads them, so each image must go to the right scanner.
def test_dhi_images_go_to_grype_and_the_rest_to_trivy():
    grype, trivy = scan_step("anchore/scan-action"), scan_step("aquasecurity/trivy-action")
    assert "if: startsWith(matrix.image, 'dhi.io/')\n" in grype
    assert "if: ${{ !startsWith(matrix.image, 'dhi.io/') }}\n" in trivy


def test_both_scanners_write_the_report_that_is_uploaded():
    [report] = re.findall(r"^          sarif_file: (\S+)$", TEXT, re.M)
    assert f"output-file: {report}\n" in scan_step("anchore/scan-action")
    assert f"output: {report}\n" in scan_step("aquasecurity/trivy-action")
