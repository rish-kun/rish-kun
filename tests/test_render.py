import unittest
import xml.etree.ElementTree as ET

from timeline.render_svg import render_svg

FOOTNOTE = (
    "Default-branch commits attributed to @rish-kun by GitHub contributor stats; "
    "private and org repos grouped by theme."
)


def month(key, groups):
    """Build one month entry from ``[(label, commits), ...]``."""
    ordered = sorted(groups, key=lambda item: (-item[1], item[0]))
    return {
        "month": key,
        "total": sum(commits for _, commits in ordered),
        "groups": [
            {
                "label": label,
                "commits": commits,
                "public": False,
                "url": "https://example.invalid/never-rendered",
                "description": "never rendered",
            }
            for label, commits in ordered
        ],
    }


def timeline(first, last, data):
    """Every month from ``first`` to ``last``; ``data`` maps month -> groups."""
    year, mon = (int(part) for part in first.split("-"))
    end = tuple(int(part) for part in last.split("-"))
    months = []
    while (year, mon) <= end:
        key = f"{year:04d}-{mon:02d}"
        months.append(month(key, data.get(key, [])))
        year, mon = (year + 1, 1) if mon == 12 else (year, mon + 1)
    return {"generatedAt": "2026-11-28T00:00:00Z", "login": "rish-kun", "months": months}


def classed(root, name):
    return [el for el in root.iter() if name in el.get("class", "").split()]


def legend_labels(root):
    labels = []
    for item in classed(root, "legend-item"):
        text = next(el for el in item.iter() if el.tag.endswith("}text"))
        labels.append(text.text)
    return labels


SAMPLE = timeline(
    "2024-01",
    "2024-12",
    {
        "2024-01": [("alpha", 5), ("beta", 3)],
        "2024-02": [("alpha", 40), ("Chess club: web & rating infra", 12)],
        "2024-06": [("beta", 1)],
        "2024-11": [("alpha", 300), ("beta", 120), ("gamma", 2)],
    },
)


class RenderSvgTest(unittest.TestCase):
    def test_svg_is_valid_xml(self):
        for theme in ("light", "dark"):
            root = ET.fromstring(render_svg(SAMPLE, theme))
            self.assertTrue(root.tag.endswith("}svg"))

    def test_svg_escapes_labels(self):
        data = timeline("2024-01", "2024-03", {"2024-02": [("Alpha & Beta <x>", 7)]})
        for theme in ("light", "dark"):
            root = ET.fromstring(render_svg(data, theme))
            self.assertEqual(legend_labels(root), ["Alpha & Beta <x>"])

    def test_top8_plus_other(self):
        groups = [(f"label-{index:02d}", 100 - index) for index in range(12)]
        data = timeline("2024-01", "2024-02", {"2024-01": groups, "2024-02": groups[:3]})
        labels = legend_labels(ET.fromstring(render_svg(data, "light")))
        self.assertEqual(len(labels), 9)
        self.assertEqual(labels[:8], [f"label-{index:02d}" for index in range(8)])
        self.assertEqual(labels[-1], "Other")

    def test_highlight_takes_first_slots(self):
        groups = [(f"label-{index:02d}", 100 - index) for index in range(12)]
        data = timeline("2024-01", "2024-02", {"2024-01": groups, "2024-02": groups[:3]})
        plain = render_svg(data, "light")
        svg = render_svg(data, "light", highlight=["label-11", "label-09"])
        labels = legend_labels(ET.fromstring(svg))
        self.assertEqual(len(labels), 9)
        self.assertEqual(labels[:2], ["label-11", "label-09"])
        self.assertEqual(labels[2:8], [f"label-{index:02d}" for index in range(6)])
        self.assertEqual(labels[-1], "Other")
        # the highlighted labels wear the first two palette colours
        swatches = [
            next(el for el in item.iter() if el.tag.endswith("}rect")).get("fill")
            for item in classed(ET.fromstring(svg), "legend-item")
        ]
        plain_swatches = [
            next(el for el in item.iter() if el.tag.endswith("}rect")).get("fill")
            for item in classed(ET.fromstring(plain), "legend-item")
        ]
        self.assertEqual(swatches, plain_swatches)
        self.assertEqual(len(set(swatches)), 9)

    def test_highlight_absent_label_ignored(self):
        groups = [(f"label-{index:02d}", 100 - index) for index in range(12)]
        data = timeline("2024-01", "2024-02", {"2024-01": groups})
        svg = render_svg(data, "dark", highlight=["not-here", "label-10", "label-10"])
        labels = legend_labels(ET.fromstring(svg))
        self.assertNotIn("not-here", svg)
        self.assertEqual(labels, ["label-10"] + [f"label-{index:02d}" for index in range(7)] + ["Other"])
        self.assertEqual(render_svg(data, "dark", highlight=["not-here"]), render_svg(data, "dark"))

    def test_no_other_entry_when_eight_or_fewer(self):
        labels = legend_labels(ET.fromstring(render_svg(SAMPLE, "dark")))
        self.assertEqual(labels[0], "alpha")
        self.assertNotIn("Other", labels)

    def test_width_attr(self):
        root = ET.fromstring(render_svg(SAMPLE, "light"))
        self.assertEqual(root.get("width"), "830")
        self.assertEqual(ET.fromstring(render_svg(SAMPLE, "light", width=600)).get("width"), "600")

    def test_start_skips_dormant_years(self):
        data = timeline(
            "2021-01",
            "2024-06",
            {"2021-01": [("old", 9)], "2021-03": [("old", 4)], "2024-03": [("new", 6)], "2024-05": [("new", 2)]},
        )
        root = ET.fromstring(render_svg(data, "light"))
        months = [el.get("data-month") for el in classed(root, "month")]
        self.assertEqual(months, ["2024-03", "2024-04", "2024-05", "2024-06"])
        self.assertEqual(legend_labels(root), ["new"])

    def test_start_prefers_longest_gap(self):
        data = timeline(
            "2020-01",
            "2024-06",
            {
                "2020-01": [("old", 5)],
                "2020-05": [("old", 3)],  # 3-month gap before this
                "2021-12": [("old", 2)],
                "2023-09": [("new", 6)],  # 20-month gap before this
                "2024-06": [("new", 1)],
            },
        )
        root = ET.fromstring(render_svg(data, "light"))
        self.assertEqual(classed(root, "month")[0].get("data-month"), "2023-09")

    def test_start_tie_takes_latest(self):
        data = timeline(
            "2022-01",
            "2023-06",
            {
                "2022-01": [("a", 1)],
                "2022-06": [("a", 1)],  # 4-month gap
                "2022-11": [("a", 1)],  # 4-month gap
                "2023-01": [("a", 1)],
            },
        )
        root = ET.fromstring(render_svg(data, "dark"))
        self.assertEqual(classed(root, "month")[0].get("data-month"), "2022-11")

    def test_start_ignores_trailing_dormancy(self):
        data = timeline("2022-01", "2023-06", {"2022-01": [("a", 1)], "2022-06": [("a", 1)]})
        root = ET.fromstring(render_svg(data, "light"))
        self.assertEqual(classed(root, "month")[0].get("data-month"), "2022-06")

    def test_start_after_longest_run_when_it_is_the_leading_one(self):
        data = timeline(
            "2020-01",
            "2022-12",
            {"2022-01": [("a", 1)], "2022-06": [("a", 1)], "2022-07": [("a", 2)]},  # 24 leading, then 4
        )
        root = ET.fromstring(render_svg(data, "light"))
        self.assertEqual(classed(root, "month")[0].get("data-month"), "2022-01")

    def test_real_other_label_and_overflow_are_told_apart(self):
        groups = [("Other", 200)] + [(f"label-{index:02d}", 100 - index) for index in range(10)]
        data = timeline("2024-01", "2024-01", {"2024-01": groups})
        labels = legend_labels(ET.fromstring(render_svg(data, "light")))
        self.assertEqual(labels[0], "Other")
        self.assertEqual(labels[-1], "Other (combined)")
        # Without a real "Other" group the overflow keeps its short name.
        data = timeline("2024-01", "2024-01", {"2024-01": groups[1:]})
        self.assertEqual(legend_labels(ET.fromstring(render_svg(data, "light")))[-1], "Other")

    def test_start_falls_back_to_first_nonzero_month(self):
        data = timeline("2024-01", "2024-06", {"2024-02": [("a", 1)], "2024-05": [("a", 2)]})
        root = ET.fromstring(render_svg(data, "light"))
        self.assertEqual(classed(root, "month")[0].get("data-month"), "2024-02")

    def test_explicit_start(self):
        data = timeline("2021-01", "2024-06", {"2021-02": [("old", 9)], "2024-03": [("new", 6)]})
        root = ET.fromstring(render_svg(data, "light", start="2021-01"))
        months = classed(root, "month")
        self.assertEqual(months[0].get("data-month"), "2021-01")
        self.assertEqual(len(months), 42)
        self.assertEqual(legend_labels(root), ["old", "new"])

    def test_window_draws_only_the_last_n_months(self):
        data = timeline(
            "2024-01",
            "2024-12",
            {"2024-02": [("old", 50)], "2024-06": [("new", 3)], "2024-12": [("new", 1)]},
        )
        root = ET.fromstring(render_svg(data, "light", window=8))
        months = [el.get("data-month") for el in classed(root, "month")]
        self.assertEqual(months, [f"2024-{m:02d}" for m in range(5, 13)])
        # Legend totals count only the drawn months.
        self.assertEqual(legend_labels(root), ["new"])
        self.assertIn("last 8 months", ET.tostring(root, encoding="unicode"))

    def test_short_range_names_every_month(self):
        data = timeline("2024-01", "2024-12", {"2024-06": [("a", 3)]})
        root = ET.fromstring(render_svg(data, "light", window=8))
        names = [el.text for el in classed(root, "month-names")[0]]
        self.assertEqual(names, ["May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])

    def test_long_range_has_no_month_names(self):
        data = timeline("2021-01", "2024-06", {"2021-02": [("old", 9)], "2024-03": [("new", 6)]})
        root = ET.fromstring(render_svg(data, "light", start="2021-01"))
        self.assertEqual(classed(root, "month-names"), [])

    def test_window_overrides_start_and_keeps_empty_months(self):
        data = timeline("2024-01", "2024-06", {"2024-01": [("a", 2)]})
        root = ET.fromstring(render_svg(data, "light", start="2024-01", window=3))
        months = [el.get("data-month") for el in classed(root, "month")]
        self.assertEqual(months, ["2024-04", "2024-05", "2024-06"])

    def test_window_longer_than_data_draws_everything(self):
        data = timeline("2024-01", "2024-03", {"2024-02": [("a", 2)]})
        root = ET.fromstring(render_svg(data, "light", window=8))
        self.assertEqual(len(classed(root, "month")), 3)

    def test_window_must_be_positive(self):
        with self.assertRaises(ValueError):
            render_svg(SAMPLE, "light", window=0)

    def test_bar_titles_list_month_and_groups(self):
        root = ET.fromstring(render_svg(SAMPLE, "light"))
        bar = next(el for el in classed(root, "month") if el.get("data-month") == "2024-11")
        title = next(el for el in bar if el.tag.endswith("}title")).text
        self.assertIn("November 2024", title)
        for line in ("alpha: 300", "beta: 120", "gamma: 2"):
            self.assertIn(line, title)

    def test_footnote_and_no_extra_fields(self):
        for theme in ("light", "dark"):
            svg = render_svg(SAMPLE, theme)
            texts = [el.text for el in ET.fromstring(svg).iter() if el.tag.endswith("}text")]
            self.assertIn(FOOTNOTE, texts)
            self.assertNotIn("never", svg)
            for element in ("gradient", "<filter", "<image", "<script", "<style"):
                self.assertNotIn(element, svg.lower())

    def test_themes_share_structure_and_are_deterministic(self):
        light, dark = render_svg(SAMPLE, "light"), render_svg(SAMPLE, "dark")
        self.assertNotEqual(light, dark)
        self.assertEqual(legend_labels(ET.fromstring(light)), legend_labels(ET.fromstring(dark)))
        self.assertEqual(render_svg(SAMPLE, "light"), light)

    def test_empty_timeline_still_renders(self):
        data = timeline("2024-01", "2024-03", {})
        root = ET.fromstring(render_svg(data, "dark"))
        self.assertEqual(legend_labels(root), [])

    def test_unknown_theme_rejected(self):
        with self.assertRaises(ValueError):
            render_svg(SAMPLE, "sepia")


if __name__ == "__main__":
    unittest.main()
