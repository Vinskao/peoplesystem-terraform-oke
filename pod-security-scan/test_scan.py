import json
import pathlib
import tempfile
import unittest

from scan import inventory, image_findings, write_registry_config


class ScanTest(unittest.TestCase):
    def test_signs_in_to_every_registry_our_images_live_in(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target = pathlib.Path(folder, "in"), pathlib.Path(folder, "out")
            source.mkdir()
            for name, host in (("dockerhub.json", "https://index.docker.io/v1/"), ("ghcr.json", "ghcr.io")):
                (source / name).write_text(json.dumps({"auths": {host: {"auth": "made-up"}}}))
            write_registry_config(source, target)
            merged = json.loads((target / "config.json").read_text())
        self.assertEqual(sorted(merged["auths"]), ["ghcr.io", "https://index.docker.io/v1/"])

    def test_covers_normal_init_ephemeral_and_unstarted_containers(self):
        digest = "sha256:" + "a" * 64
        config = "b" * 64
        pod = {
            "metadata": {"namespace": "app", "name": "one"},
            "spec": {
                "containers": [{"name": "app", "image": "example/app:latest"},
                               {"name": "sidecar", "image": "example/sidecar:v1"}],
                "initContainers": [{"name": "init", "image": "example/init:v1"}],
                "ephemeralContainers": [{"name": "debug", "image": "example/debug:v1"}],
            },
            "status": {
                "containerStatuses": [{"name": "app", "imageID": "docker-pullable://example/app@" + digest}],
                "initContainerStatuses": [{"name": "init", "imageID": config}],
            },
        }
        actual = inventory([pod])
        self.assertEqual(actual["example/app@" + digest], [("app/one/app", None)])
        self.assertEqual(actual["example/init:v1"], [("app/one/init", "sha256:" + config)])
        self.assertEqual(actual["example/debug:v1"], [("app/one/debug", "")])
        self.assertEqual(actual["example/sidecar:v1"], [("app/one/sidecar", "")])

    def test_checks_config_id_and_deduplicates_findings(self):
        finding = {"VulnerabilityID": "CVE-TEST", "PkgName": "apt", "InstalledVersion": "1",
                   "FixedVersion": "2", "Severity": "HIGH"}
        report = {"Metadata": {"ImageID": "sha256:config"},
                  "Results": [{"Vulnerabilities": [finding, finding]}]}
        self.assertEqual(image_findings(report, "sha256:config"), [finding])
        with self.assertRaises(ValueError):
            image_findings(report, "sha256:different")


if __name__ == "__main__":
    unittest.main()
