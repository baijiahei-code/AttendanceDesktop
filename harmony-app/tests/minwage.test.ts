import { describe, it, expect } from 'vitest';
import {
  MIN_WAGE_PROVINCES,
  MIN_WAGE_ROWS,
  MIN_WAGE_COUNTY_ROWS,
  minWageRegions,
  minWageOf,
  minWageFirst,
  minWageCounties,
  minWageCountyOf,
  minWageAt,
  MinWageRow,
  MinWageCountyRow
} from '../core/minwage.data';

/**
 * 最低工资表来自桌面版 `app/wage_table.py`（scripts/export_minwage.py 导出）。
 * 这里锁住规模与几个公开可查的值，防止导出脚本出错或数据被手改。
 */
describe('minwage.data（与桌面版一致）', () => {
  it('省份 31 个', () => {
    expect(MIN_WAGE_PROVINCES.length).toBe(31);
  });

  it('地级行政区 341 条', () => {
    expect(MIN_WAGE_ROWS.length).toBe(341);
  });

  it('县区 2866 条', () => {
    expect(MIN_WAGE_COUNTY_ROWS.length).toBe(2866);
  });

  it('省份顺序：常用省在前（北京、上海、广东…）', () => {
    expect(MIN_WAGE_PROVINCES.slice(0, 3)).toEqual(['北京', '上海', '广东']);
    expect(MIN_WAGE_PROVINCES).toContain('黑龙江');
  });

  it('上海：2740 / 25.0', () => {
    const r = minWageOf('上海', '上海市');
    expect(r).not.toBeNull();
    expect(r?.month).toBe(2740);
    expect(r?.hour).toBe(25);
  });

  it('北京：2540 / 27.7', () => {
    const r = minWageOf('北京', '北京市');
    expect(r?.month).toBe(2540);
    expect(r?.hour).toBe(27.7);
  });

  it('直辖市与县区：天津全市一档，重庆 12 县二档', () => {
    expect(minWageOf('天津', '天津市')?.month).toBe(2510);
    expect(minWageAt('重庆', '重庆市', '渝中区')?.month).toBe(2500);
    expect(minWageAt('重庆', '重庆市', '城口县')?.month).toBe(2360);
    expect(minWageAt('重庆', '重庆市', '城口县')?.hour).toBe(24);
  });

  it('县区档：安徽/四川/黑龙江/内蒙古/新疆/吉林', () => {
    expect(minWageAt('安徽', '池州', '东至县')?.month).toBe(2220);
    expect(minWageAt('安徽', '池州', '贵池区')?.month).toBe(2330);
    expect(minWageAt('四川', '成都', '简阳市')?.month).toBe(2360);
    expect(minWageAt('四川', '甘孜', '色达县')?.month).toBe(2500);
    expect(minWageAt('黑龙江', '哈尔滨', '尚志市')?.month).toBe(2050);
    expect(minWageAt('黑龙江', '哈尔滨', '道里区')?.month).toBe(2350);
    expect(minWageAt('内蒙古', '乌兰察布', '四子王旗')?.month).toBe(2360);
    expect(minWageAt('新疆', '自治区直辖县级行政区', '北屯市')?.month).toBe(1930);
    expect(minWageOf('吉林', '辽源')?.month).toBe(1870);
  });

  it('省级通知单列的风景区/管理区/特区/新区', () => {
    expect(minWageAt('安徽', '池州', '九华山风景区')?.month).toBe(2330);
    expect(minWageAt('安徽', '黄山', '黄山风景区')?.month).toBe(2220);
    expect(minWageAt('安徽', '淮南', '毛集实验区')?.month).toBe(2330);
    expect(minWageAt('江西', '九江', '庐山风景名胜区（庐山管理局）')?.month).toBe(2090);
    expect(minWageAt('江西', '上饶', '三清山风景名胜区')?.month).toBe(1950);
    expect(minWageAt('湖北', '十堰', '武当山旅游经济特区')?.month).toBe(1970);
    expect(minWageAt('湖南', '岳阳', '屈原管理区')?.month).toBe(1800);
    expect(minWageAt('湖南', '常德', '柳叶湖旅游度假区')?.month).toBe(2000);
    expect(minWageAt('吉林', '延边', '长白山保护开发区')?.month).toBe(2020);
    expect(minWageAt('四川', '广安', '川渝高竹新区')?.month).toBe(2500);
    expect(minWageAt('黑龙江', '黑河', '五大连池风景区')?.month).toBe(2050);
  });

  it('广州 2680 / 深圳 2700（同省不同档）', () => {
    expect(minWageOf('广东', '广州')?.month).toBe(2680);
    expect(minWageOf('广东', '广州')?.hour).toBe(25.4);
    expect(minWageOf('广东', '深圳')?.month).toBe(2700);
    expect(minWageOf('广东', '深圳')?.hour).toBe(25.4);
  });

  it('查不到的地区返回 null（不静默换成别的城市）', () => {
    expect(minWageOf('上海', '不存在的区')).toBeNull();
    expect(minWageOf('不存在的省', '全市统一')).toBeNull();
    expect(minWageAt('安徽', '池州', '不存在的县')).toBeNull();
    expect(minWageAt('安徽', '不存在的市', '')).toBeNull();
  });

  it('每个市至少一条，且 minWageRegions 与 minWageFirst 自洽', () => {
    for (const p of MIN_WAGE_PROVINCES) {
      const cities = minWageRegions(p);
      expect(cities.length).toBeGreaterThan(0);
      const first = minWageFirst(p);
      expect(first).not.toBeNull();
      expect(first?.region).toBe(cities[0]);
    }
  });

  it('县区索引与县区行一致（每个县区都能查回自己）', () => {
    const seen = new Set<string>();
    for (const row of MIN_WAGE_COUNTY_ROWS) {
      const key = `${row.province}/${row.city}/${row.county}`;
      expect(seen.has(key)).toBe(false);
      seen.add(key);
      const found: MinWageCountyRow | null =
        minWageCountyOf(row.province, row.city, row.county);
      expect(found).not.toBeNull();
      expect(found?.month).toBe(row.month);
      expect(found?.hour).toBe(row.hour);
      // 本市的县区名列表里必须有它
      expect(minWageCounties(row.province, row.city)).toContain(row.county);
    }
  });

  it('不设县区的市（东莞/中山/嘉峪关）县区列表为空', () => {
    expect(minWageCounties('广东', '东莞')).toEqual([]);
    expect(minWageCounties('广东', '中山')).toEqual([]);
    expect(minWageCounties('甘肃', '嘉峪关')).toEqual([]);
    expect(minWageAt('广东', '东莞', '')?.month).toBe(2300);
  });

  it('每个地级市都能按名字查回自己', () => {
    for (const row of MIN_WAGE_ROWS) {
      const found: MinWageRow | null = minWageOf(row.province, row.region);
      expect(found).not.toBeNull();
      expect(found?.month).toBe(row.month);
      expect(found?.hour).toBe(row.hour);
    }
  });

  it('(省, 地区) 无重复', () => {
    const seen = new Set<string>();
    for (const row of MIN_WAGE_ROWS) {
      const key = `${row.province}/${row.region}`;
      expect(seen.has(key)).toBe(false);
      seen.add(key);
    }
  });

  it('数值合理：月 500~20000，时 5~200（含县区）', () => {
    for (const row of MIN_WAGE_ROWS) {
      expect(row.month).toBeGreaterThanOrEqual(500);
      expect(row.month).toBeLessThanOrEqual(20000);
      expect(row.hour).toBeGreaterThanOrEqual(5);
      expect(row.hour).toBeLessThanOrEqual(200);
    }
    for (const row of MIN_WAGE_COUNTY_ROWS) {
      expect(row.month).toBeGreaterThanOrEqual(500);
      expect(row.month).toBeLessThanOrEqual(20000);
      expect(row.hour).toBeGreaterThanOrEqual(5);
      expect(row.hour).toBeLessThanOrEqual(200);
    }
  });
});
