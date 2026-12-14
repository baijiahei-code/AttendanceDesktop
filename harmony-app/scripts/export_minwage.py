"""从桌面版最低工资表导出 → core/minwage.data.ts。

数据只有一个源头：桌面版 app/wage_table.py（地级市档位）、app/divisions.py（县区名录）、
app/county_wages.py（县区差异）。本脚本把它们导出为鸿蒙端的紧凑分档表，并在模块加载时
一次性展开成 MinWageRow / MinWageCountyRow 及查询索引。

改数据请改桌面版，然后重新运行本脚本：
    python harmony-app/scripts/export_minwage.py [--out <输出路径>]

只读导入 app.wages，不修改任何桌面项目文件。
"""
from __future__ import annotations

import argparse
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent            # harmony-app/
DESKTOP = ROOT.parent         # 仓库根（桌面版 app/ 与 harmony-app/ 同级）
DEFAULT_OUT = ROOT / "core" / "minwage.data.ts"

if not (DESKTOP / "app" / "wages.py").exists():
    raise SystemExit(
        "[ERROR] 找不到桌面版代码：%s\n"
        "        本脚本必须在完整仓库里运行（app/ 与 harmony-app/ 同级）。"
        % (DESKTOP / "app")
    )

sys.path.insert(0, str(DESKTOP))
from app import wages  # noqa: E402


def ts_str(s: str) -> str:
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def ts_num(x: float) -> str:
    v = float(x)
    return repr(v)


def region_tiers(province: str) -> list[tuple[tuple[float, float], list[str]]]:
    """按城市顺序展开地级市档位（连续同档合并，保持城市顺序）。"""
    groups: list[tuple[tuple[float, float], list[str]]] = []
    for city in wages.get_regions(province):
        rate = wages.get(province, city)
        if rate is None:
            raise RuntimeError(f"工资表缺城市值：{province}/{city}")
        if groups and groups[-1][0] == rate:
            groups[-1][1].append(city)
        else:
            groups.append((rate, [city]))
    return groups


def county_tiers(province: str, city: str) -> list[tuple[tuple[float, float], list[str]]]:
    """按 divisions.py 顺序展开县区档位（连续同档合并，保持县区顺序）。"""
    groups: list[tuple[tuple[float, float], list[str]]] = []
    for county in wages.get_counties(province, city):
        rate = wages.get(province, city, county)
        if rate is None:
            raise RuntimeError(f"工资表缺县区值：{province}/{city}/{county}")
        if groups and groups[-1][0] == rate:
            groups[-1][1].append(county)
        else:
            groups.append((rate, [county]))
    return groups


def ts_names(names: list[str]) -> str:
    return "[" + ", ".join(ts_str(n) for n in names) + "]"


def ts_rate(m: float, h: float, names: list[str]) -> str:
    return f"{{ month: {ts_num(m)}, hour: {ts_num(h)}, names: {ts_names(names)} }}"


def build_ts() -> str:
    lines: list[str] = []
    a = lines.append

    a("/**")
    a(" * 最低工资标准表（省 → 地级市 → 县区；月最低工资 / 非全日制小时最低工资）。")
    a(" *")
    a(" * ⚠ 本文件由 harmony-app/scripts/export_minwage.py 从桌面版 app/wage_table.py")
    a(" *   （+ divisions.py / county_wages.py）自动生成，**不要手改**：")
    a(" *   改数据请改桌面版后重新运行导出脚本。")
    a(" */")
    a("")
    a("export class MinWageRow {")
    a("  province: string;")
    a("  region: string;")
    a("  month: number;")
    a("  hour: number;")
    a("")
    a("  constructor(province: string, region: string, month: number, hour: number) {")
    a("    this.province = province;")
    a("    this.region = region;")
    a("    this.month = month;")
    a("    this.hour = hour;")
    a("  }")
    a("}")
    a("")
    a("/** 县区级标准行（province/city/county 三级主键）。 */")
    a("export class MinWageCountyRow {")
    a("  province: string;")
    a("  city: string;")
    a("  county: string;")
    a("  month: number;")
    a("  hour: number;")
    a("")
    a("  constructor(province: string, city: string, county: string,")
    a("              month: number, hour: number) {")
    a("    this.province = province;")
    a("    this.city = city;")
    a("    this.county = county;")
    a("    this.month = month;")
    a("    this.hour = hour;")
    a("  }")
    a("}")
    a("")
    a("/** 同一档位下的地名（城市或县区）列表。 */")
    a("interface RateTier {")
    a("  month: number;")
    a("  hour: number;")
    a("  names: string[];")
    a("}")
    a("")
    a("interface RegionProvince {")
    a("  province: string;")
    a("  tiers: RateTier[];")
    a("}")
    a("")
    a("interface CountyCity {")
    a("  city: string;")
    a("  tiers: RateTier[];")
    a("}")
    a("")
    a("interface CountyProvince {")
    a("  province: string;")
    a("  cities: CountyCity[];")
    a("}")
    a("")

    a("/** 省份显示顺序（常用省在前，与桌面版一致）。 */")
    a("export const MIN_WAGE_PROVINCES: string[] = [")
    for p in wages.PROVINCES:
        a(f"  {ts_str(p)},")
    a("];")
    a("")

    a("/** 地级市档位：省 → [(月, 时, 城市...)]（城市顺序即桌面版顺序）。 */")
    a("const REGION_DATA: RegionProvince[] = [")
    for p in wages.PROVINCES:
        tiers = region_tiers(p)
        if len(tiers) == 1:
            (m, h), cs = tiers[0]
            a(f"  {{ province: {ts_str(p)}, tiers: [{ts_rate(m, h, cs)}] }},")
        else:
            a(f"  {{ province: {ts_str(p)}, tiers: [")
            for (m, h), cs in tiers:
                a(f"    {ts_rate(m, h, cs)},")
            a("  ] },")
    a("];")
    a("")

    a("/** 县区档位：省 → 市 → [(月, 时, 县区...)]（保持 divisions.py 中的县区顺序）。 */")
    a("const COUNTY_DATA: CountyProvince[] = [")
    for p in wages.PROVINCES:
        cities = []
        for c in wages.get_cities(p):
            tiers = county_tiers(p, c)
            if tiers:
                cities.append((c, tiers))
        if not cities:
            continue
        a(f"  {{ province: {ts_str(p)}, cities: [")
        for c, tiers in cities:
            if len(tiers) == 1:
                (m, h), xs = tiers[0]
                a(f"    {{ city: {ts_str(c)}, tiers: [{ts_rate(m, h, xs)}] }},")
            else:
                a(f"    {{ city: {ts_str(c)}, tiers: [")
                for (m, h), xs in tiers:
                    a(f"      {ts_rate(m, h, xs)},")
                a("    ] },")
        a("  ] },")
    a("];")
    a("")

    a("function buildRegionRows(): MinWageRow[] {")
    a("  const rows: MinWageRow[] = [];")
    a("  for (const p of REGION_DATA) {")
    a("    for (const t of p.tiers) {")
    a("      for (const region of t.names) {")
    a("        rows.push(new MinWageRow(p.province, region, t.month, t.hour));")
    a("      }")
    a("    }")
    a("  }")
    a("  return rows;")
    a("}")
    a("")
    a("function buildCountyRows(): MinWageCountyRow[] {")
    a("  const rows: MinWageCountyRow[] = [];")
    a("  for (const p of COUNTY_DATA) {")
    a("    for (const city of p.cities) {")
    a("      for (const t of city.tiers) {")
    a("        for (const county of t.names) {")
    a("          rows.push(new MinWageCountyRow(")
    a("            p.province, city.city, county, t.month, t.hour));")
    a("        }")
    a("      }")
    a("    }")
    a("  }")
    a("  return rows;")
    a("}")
    a("")
    a("/** 全部地级行政区（顺序：省份顺序 + 省内原顺序）。 */")
    a("export const MIN_WAGE_ROWS: MinWageRow[] = buildRegionRows();")
    a("")
    a("/** 全部县区（顺序：省份 → 市 → divisions.py 中的县区顺序）。 */")
    a("export const MIN_WAGE_COUNTY_ROWS: MinWageCountyRow[] = buildCountyRows();")
    a("")
    a("/** 省份 → 该省地级行政区（保序）；模块级建一次，查询 O(1)。 */")
    a("const BY_PROVINCE: Map<string, string[]> = new Map<string, string[]>();")
    a("const BY_REGION: Map<string, MinWageRow> = new Map<string, MinWageRow>();")
    a("for (const row of MIN_WAGE_ROWS) {")
    a("  const regions: string[] | undefined = BY_PROVINCE.get(row.province);")
    a("  if (regions === undefined) {")
    a("    BY_PROVINCE.set(row.province, [row.region]);")
    a("  } else {")
    a("    regions.push(row.region);")
    a("  }")
    a("  BY_REGION.set(`${row.province}/${row.region}`, row);")
    a("}")
    a("")
    a("/** `${省}/${市}` → 县区名列表（保序）。 */")
    a("const COUNTIES_BY_CITY: Map<string, string[]> = new Map<string, string[]>();")
    a("/** `${省}/${市}/${县区}` → 县区标准行；模块级建一次，查询 O(1)。 */")
    a("const COUNTY_BY_KEY: Map<string, MinWageCountyRow> =")
    a("  new Map<string, MinWageCountyRow>();")
    a("for (const row of MIN_WAGE_COUNTY_ROWS) {")
    a("  const key: string = `${row.province}/${row.city}`;")
    a("  const counties: string[] | undefined = COUNTIES_BY_CITY.get(key);")
    a("  if (counties === undefined) {")
    a("    COUNTIES_BY_CITY.set(key, [row.county]);")
    a("  } else {")
    a("    counties.push(row.county);")
    a("  }")
    a("  COUNTY_BY_KEY.set(`${key}/${row.county}`, row);")
    a("}")
    a("")
    a("/** 某省下的地级行政区名（保序；返回只读共享数组，调用方不要原地改）。 */")
    a("export function minWageRegions(province: string): string[] {")
    a("  return BY_PROVINCE.get(province) ?? [];")
    a("}")
    a("")
    a("/** 查某省某地级市的标准；查不到返回 null（**不静默替换成别的城市**）。 */")
    a("export function minWageOf(province: string, region: string): MinWageRow | null {")
    a("  return BY_REGION.get(`${province}/${region}`) ?? null;")
    a("}")
    a("")
    a("/** 某省某市下辖的县区名（保序；不设县区的市返回空数组）。 */")
    a("export function minWageCounties(province: string, city: string): string[] {")
    a("  return COUNTIES_BY_CITY.get(`${province}/${city}`) ?? [];")
    a("}")
    a("")
    a("/** 查某省某市某县区的标准；查不到返回 null。 */")
    a("export function minWageCountyOf(province: string, city: string,")
    a("                                 county: string): MinWageCountyRow | null {")
    a("  return COUNTY_BY_KEY.get(`${province}/${city}/${county}`) ?? null;")
    a("}")
    a("")
    a("/** 取某地标准：county 为空取市级行，非空取县区行；查不到返回 null。 */")
    a("export function minWageAt(province: string, city: string,")
    a("                            county: string): MinWageRow | null {")
    a("  if (county.length === 0) {")
    a("    return BY_REGION.get(`${province}/${city}`) ?? null;")
    a("  }")
    a("  const c: MinWageCountyRow | null =")
    a("    COUNTY_BY_KEY.get(`${province}/${city}/${county}`) ?? null;")
    a("  if (c === null) {")
    a("    return null;")
    a("  }")
    a("  return new MinWageRow(c.province, c.city, c.month, c.hour);")
    a("}")
    a("")
    a("/** 全省第一个地级行政区（“全省未细分”场景，与桌面版 get(p) 行为一致）。 */")
    a("export function minWageFirst(province: string): MinWageRow | null {")
    a("  const regions: string[] | undefined = BY_PROVINCE.get(province);")
    a("  if (regions === undefined || regions.length === 0) {")
    a("    return null;")
    a("  }")
    a("  return BY_REGION.get(`${province}/${regions[0]}`) ?? null;")
    a("}")
    a("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="导出最低工资表到鸿蒙 core/minwage.data.ts")
    ap.add_argument("--out", type=pathlib.Path, default=DEFAULT_OUT, help="输出 TS 文件路径")
    args = ap.parse_args(argv)
    out = args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build_ts(), encoding="utf-8")

    city_count = sum(len(wages.get_regions(p)) for p in wages.PROVINCES)
    county_count = sum(len(wages.get_counties(p, c))
                       for p in wages.PROVINCES for c in wages.get_cities(p))
    print(f"省份 {len(wages.PROVINCES)} 个，地级 {city_count} 条，"
          f"县区 {county_count} 条 → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
