import subprocess


def ladder(tree, *, window=False):
    def cell(node, key):
        return int(subprocess.check_output(["fdtget", "-tu", tree, "/adc-keys" + node, key]))

    values = [cell("", "keyup-threshold-microvolt"), cell("", "poll-interval")]
    for button in ("volume-up", "volume-down", "back"):
        node = "/button-" + button
        values.extend([cell(node, "linux,code"), cell(node, "press-threshold-microvolt")])
    options = "ladder=" + ",".join(map(str, values))
    if window:
        tolerance = cell("", "polaroid,press-tolerance-microvolt")
        if tolerance != 122000:
            raise ValueError("unexpected Polaroid ADC tolerance")
        options += f" tolerance_uv={tolerance}"
    return options
