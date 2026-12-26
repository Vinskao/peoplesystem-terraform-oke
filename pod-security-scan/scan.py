"""Inventory Kubernetes pod images, scan with Trivy, send a Telegram summary."""
import collections
import json
import os
import pathlib
import re
import ssl
import subprocess
import time
import urllib.request

SA = pathlib.Path("/var/run/secrets/kubernetes.io/serviceaccount")
DIGEST = re.compile(r"^(?:sha256:)?[a-f0-9]{64}$")


def inventory(pods):
    images = collections.defaultdict(list)
    for pod in pods:
        meta = pod["metadata"]
        for spec_key, status_key in (
            ("containers", "containerStatuses"),
            ("initContainers", "initContainerStatuses"),
            ("ephemeralContainers", "ephemeralContainerStatuses"),
        ):
            statuses = {item["name"]: item for item in pod.get("status", {}).get(status_key, [])}
            for container in pod["spec"].get(spec_key, []):
                name = container["name"]
                image = container["image"]
                image_id = statuses.get(name, {}).get("imageID", "").split("://")[-1]
                expected = ""
                if "@sha256:" in image_id:
                    image, expected = image_id, None
                elif DIGEST.fullmatch(image_id):
                    expected = "sha256:" + image_id.removeprefix("sha256:")
                elif "@sha256:" in image:
                    expected = None
                images[image].append((f'{meta["namespace"]}/{meta["name"]}/{name}', expected))
    return images


def image_findings(report, expected):
    if expected and report.get("Metadata", {}).get("ImageID") != expected:
        raise ValueError("registry image does not match the running container")
    findings = {}
    fields = ("VulnerabilityID", "PkgName", "InstalledVersion", "FixedVersion", "Severity")
    for result in report.get("Results", []):
        for finding in result.get("Vulnerabilities", []):
            row = {key: finding.get(key, "") for key in fields}
            findings[tuple(row.values())] = row
    return list(findings.values())


def list_pods():
    request = urllib.request.Request(
        "https://kubernetes.default.svc/api/v1/pods",
        headers={"Authorization": "Bearer " + (SA / "token").read_text().strip()},
    )
    with urllib.request.urlopen(request, context=ssl.create_default_context(cafile=str(SA / "ca.crt")), timeout=30) as response:
        return json.load(response)["items"]


def write_registry_config(source, target):
    """Trivy reads one sign-in file; our images live in two registries."""
    auths = {}
    for path in sorted(pathlib.Path(source).glob("*.json")):
        auths.update(json.loads(path.read_text()).get("auths", {}))
    target = pathlib.Path(target)
    target.mkdir(parents=True, exist_ok=True)
    (target / "config.json").write_text(json.dumps({"auths": auths}))


def scan_image(image, timeout):
    result = subprocess.run(
        ["/tools/trivy", "image", "--image-src", "remote", "--platform", "linux/arm64",
         "--scanners", "vuln", "--format", "json", "--timeout", f"{timeout - 5}s", "--", image],
        capture_output=True, text=True, timeout=timeout, check=True,
    )
    report = json.loads(result.stdout)
    if not report.get("Results"):
        raise ValueError("scanner returned no package results")
    return report


def notify(message):
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    payload = json.dumps({"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": message}).encode()
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=payload, headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response).get("ok") is True
    except (OSError, ValueError):
        return False


def main():
    totals = collections.Counter()
    gaps = []
    urgent = []
    pods = []
    try:
        write_registry_config("/registry", os.environ["DOCKER_CONFIG"])
    except (OSError, ValueError, KeyError):
        gaps.append("無法讀取映像倉庫的登入設定")
    try:
        pods = list_pods()
    except (OSError, ValueError, KeyError):
        gaps.append("無法從 Kubernetes 取得 Pod 清單")
    images = inventory(pods)
    if not images and not gaps:
        gaps.append("Pod 清單沒有可掃描的容器")
    deadline = time.monotonic() + 40 * 60
    scanned = 0
    for image, containers in sorted(images.items()):
        timeout = min(240, int(deadline - time.monotonic()))
        try:
            if timeout <= 10:
                raise ValueError("scan budget exhausted")
            report = scan_image(image, timeout)
        except (OSError, subprocess.SubprocessError, ValueError):
            gaps.extend(f"{name}：映像掃描失敗" for name, _ in containers)
            print(json.dumps({"image": image, "containers": [name for name, _ in containers],
                              "status": "scan_failed"}), flush=True)
            continue
        verified = []
        for name, expected in containers:
            if expected == "":
                gaps.append(f"{name}：僅掃描宣告的標籤，未確認實際映像")
            elif expected and report.get("Metadata", {}).get("ImageID") != expected:
                gaps.append(f"{name}：登錄檔映像與 Pod 不符")
            else:
                verified.append(name)
        findings = image_findings(report, None)
        totals.update(row["Severity"] for row in findings)
        for row in findings:
            if row["Severity"] in {"CRITICAL", "HIGH"} and row["FixedVersion"]:
                urgent.append((row["Severity"], row["VulnerabilityID"], row["PkgName"]))
        scanned += 1
        print(json.dumps({"image": image, "verified": verified, "findings": findings}), flush=True)
    heading = "完成，有覆蓋缺口" if gaps else "完成"
    stats = "、".join(f"{severity} {totals[severity]}" for severity in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN"))
    lines = [f"OKE 每月 Pod 映像資安掃描｜{heading}",
             f"Pod {len(pods)} 個；映像參照掃描 {scanned}/{len(images)}；容器覆蓋缺口 {len(gaps)}",
             stats]
    if urgent:
        lines.append("優先修補項目（節錄）")
        lines.extend(f"{severity} {cve} {package}" for severity, cve, package in sorted(set(urgent))[:8])
    if gaps:
        lines.append("覆蓋缺口（節錄）")
        lines.extend(gaps[:5])
        for gap in gaps:
            print(json.dumps({"coverage_gap": gap}, ensure_ascii=False), flush=True)
    lines.append("完整結果見 OKE pod-security-scan Job 日誌。")
    sent = notify("\n".join(lines)[:3900])
    print(f"telegram_sent={str(sent).lower()} coverage_gaps={len(gaps)} scanned={scanned}/{len(images)}",
          flush=True)
    return 1 if gaps or not sent else 0


if __name__ == "__main__":
    raise SystemExit(main())
