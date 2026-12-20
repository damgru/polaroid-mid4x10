"""Read-only checks for official stable Chrome and YouTube package availability."""


def check(run) -> dict[str, bool]:
    """Return package installation and launcher evidence without launching apps."""
    def command(value):
        result = run(value)
        return result if isinstance(result, str) else ""

    result = {}
    for key, package in (("chrome", "com.android.chrome"), ("youtube", "com.google.android.youtube")):
        installed_output = command(f"pm list packages --user 0 {package}")
        installed = any(line.strip() == f"package:{package}" for line in installed_output.splitlines())
        launcher_output = command(
            "cmd package resolve-activity --brief --components --user 0 "
            f"-a android.intent.action.MAIN -c android.intent.category.LAUNCHER -p {package}"
        )
        launcher = installed and any(
            line.strip().startswith(package + "/") for line in launcher_output.splitlines()
        )
        result[f"apps_{key}_installed"] = installed
        result[f"apps_{key}_launcher"] = launcher
    return result
