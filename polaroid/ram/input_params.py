import subprocess


def ladder(tree):
    def cell(node, key):
        return int(subprocess.check_output(["fdtget", "-tu", tree, "/adc-keys" + node, key]))

    values = [cell("", "keyup-threshold-microvolt"), cell("", "poll-interval")]
    for button in ("volume-up", "volume-down", "back"):
        node = "/button-" + button
        values.extend([cell(node, "linux,code"), cell(node, "press-threshold-microvolt")])
    return "ladder=" + ",".join(map(str, values))
