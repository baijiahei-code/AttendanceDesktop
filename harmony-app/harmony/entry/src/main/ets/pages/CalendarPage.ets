/**
 * 考勤日历页（对应桌面版 `app/pages_calendar.py`）。
 *
 * 版式与桌面版一致：操作条（4 颗按钮）与考勤统计小条都是页面级独立一行/一组，
 * 月历卡里只有「标题 + 星期 + 日期格 + 图例」；右侧是选中日期的编辑面板。
 * 数据来自 `@Param snap`，所有编辑动作通过 `@Event` 回到外壳。
 */
import { DAY_PALETTES, DayPalette, dayPaletteOf } from '../core/config';
import { STATUS_LABELS } from '../core/model';
import { CalCell, CalStat, Snap } from '../model/Snap';
import { Chip, DAY_CELL_ASPECT, DayCell, StatPill } from './components';
import { BG_CARD, C_ACCENT, C_HINT, C_LABEL, C_SEL_BG, C_TEXT } from './theme';

/** 窄于此宽度时右侧「当天编辑」换到月历下方（对应桌面版 ResponsiveColumns）。 */
const CAL_STACK_BREAKPOINT: number = 760;

@ComponentV2
export struct CalendarPage {
  @Param snap: Snap = new Snap();
  @Param locked: boolean = false;
  /** 选中日的两个输入框文本（由外壳持有，避免输入时被重算冲掉） */
  @Param selOt: string = '0';
  @Param selLeave: string = '0';

  /** 窄窗口：月历 / 当日编辑上下堆叠（根容器 onAreaChange 更新） */
  @Local stacked: boolean = false;

  @Event onFillApi: () => void = () => {
  };
  @Event onFillLocal: () => void = () => {
  };
  @Event onFillDefault: () => void = () => {
  };
  @Event onClear: () => void = () => {
  };
  @Event onPickDay: (day: number) => void = (day: number) => {
  };
  @Event onStatus: (s: string) => void = (s: string) => {
  };
  @Event onMark: (m: number) => void = (m: number) => {
  };
  @Event onOt: (v: string) => void = (v: string) => {
  };
  @Event onLeave: (v: string) => void = (v: string) => {
  };

  private chipActive(label: string): boolean {
    return this.snap.selStatus === label;
  }

  /** 空格子（day=0）与有内容的格子必须能区分，且选中态要进 key（否则点了不变色）。 */
  private cellKey(c: CalCell): string {
    const sel: string = c.day === this.snap.selDay ? 'S' : 'n';
    return `${c.day}-${c.status}-${c.mark}-${sel}`;
  }

  private rowKey(week: CalCell[]): string {
    let s: string = `sel${this.snap.selDay}`;
    for (const c of week) {
      s = s + '|' + c.day + c.status + c.mark;
    }
    return s;
  }

  /** 标记下拉当前显示文字（与桌面版 QComboBox 选项一致）。 */
  private markLabel(): string {
    if (this.snap.selMark === 1) {
      return '法定节假日';
    }
    if (this.snap.selMark === 2) {
      return '其他视为提供正常劳动的天数';
    }
    return '（无标记）';
  }

  private markOptions(): SelectOption[] {
    const out: SelectOption[] = [];
    out.push({ value: '（无标记）' });
    out.push({ value: '法定节假日' });
    out.push({ value: '其他视为提供正常劳动的天数' });
    return out;
  }

  build() {
    // 与桌面版一致：操作条是页面级独立一行（按钮靠右，配色/边框与桌面版 QSS 对齐）。
    Column({ space: 10 }) {
      Flex({ wrap: FlexWrap.Wrap, justifyContent: FlexAlign.End }) {
        Button('🌐 API 一键铺（联网）')
          .type(ButtonType.Normal)
          .fontSize(11)
          .fontWeight(FontWeight.Medium)
          .height(30)
          .padding({ left: 10, right: 10 })
          .margin({ left: 8, bottom: 4 })
          .enabled(!this.locked)
          .backgroundColor('#ECFDF5')
          .fontColor('#065F46')
          .border({ width: 1, color: '#A7F3D0' })
          .borderRadius(9)
          .onClick(() => this.onFillApi())
        Button('📋 铺本地表（法定节假日/调休）')
          .type(ButtonType.Normal)
          .fontSize(11)
          .fontWeight(FontWeight.Medium)
          .height(30)
          .padding({ left: 10, right: 10 })
          .margin({ left: 8, bottom: 4 })
          .enabled(!this.locked)
          .backgroundColor('#F5F3FF')
          .fontColor('#5B21B6')
          .border({ width: 1, color: '#DDD6FE' })
          .borderRadius(9)
          .onClick(() => this.onFillLocal())
        Button('✨ 一键铺（周末休/工作日上）')
          .type(ButtonType.Normal)
          .fontSize(11)
          .fontWeight(FontWeight.Medium)
          .height(30)
          .padding({ left: 10, right: 10 })
          .margin({ left: 8, bottom: 4 })
          .enabled(!this.locked)
          .backgroundColor(C_SEL_BG)
          .fontColor(C_ACCENT)
          .border({ width: 1, color: '#C7D2FE' })
          .borderRadius(9)
          .onClick(() => this.onFillDefault())
        Button('清空考勤')
          .type(ButtonType.Normal)
          .fontSize(11)
          .fontWeight(FontWeight.Medium)
          .height(30)
          .padding({ left: 10, right: 10 })
          .margin({ left: 8, bottom: 4 })
          .enabled(!this.locked)
          .backgroundColor('#FFFFFF')
          .fontColor('#D92D20')
          .border({ width: 1, color: '#FCD0CB' })
          .borderRadius(9)
          .onClick(() => this.onClear())
      }
      .width('100%')

      // 统计小条：与桌面版一致，5 个一行（9 个 = 5 + 4）
      Row({ space: 6 }) {
        ForEach(this.snap.calStats.slice(0, 5), (s: CalStat) => {
          StatPill({ label: s.label, value: s.value })
            .layoutWeight(1)
        }, (s: CalStat) => `a-${s.label}-${s.value}`)
      }
      .width('100%')

      Row({ space: 6 }) {
        ForEach(this.snap.calStats.slice(5), (s: CalStat) => {
          StatPill({ label: s.label, value: s.value })
            .layoutWeight(1)
        }, (s: CalStat) => `b-${s.label}-${s.value}`)
        if (this.snap.calStats.length < 10) {
          Blank().layoutWeight(1)
        }
      }
      .width('100%')

      // 宽屏：左月历 / 右当天编辑（与桌面版排版一致）；窄屏自动上下堆叠
      if (this.stacked) {
        Column({ space: 10 }) {
          this.calendarCard()
          this.dayPanel()
        }
        .width('100%')
      } else {
        Row({ space: 14 }) {
          Column() {
            this.calendarCard()
          }
          .layoutWeight(1)

          Column() {
            this.dayPanel()
          }
          .width(300)
        }
        .width('100%')
        .alignItems(VerticalAlign.Top)
      }
    }
    .width('100%')
    .alignItems(HorizontalAlign.Start)
    .onAreaChange((oldValue: Area, newValue: Area) => {
      const w: number = newValue.width as number;
      const next: boolean = w < CAL_STACK_BREAKPOINT;
      if (next !== this.stacked) {
        this.stacked = next;
      }
    })
  }

  @Builder
  calendarCard() {
    Column({ space: 8 }) {
      Text(`考勤 · ${this.snap.year} 年 ${this.snap.month} 月`)
        .fontSize(14)
        .fontWeight(FontWeight.Bold)
        .fontColor('#0F172A')
        .width('100%')

      Row({ space: 6 }) {
        ForEach(['一', '二', '三', '四', '五', '六', '日'], (w: string) => {
          Text(w)
            .fontSize(12)
            .fontColor(C_LABEL)
            .fontWeight(FontWeight.Medium)
            .layoutWeight(1)
            .textAlign(TextAlign.Center)
            .padding({ top: 2, bottom: 2 })
        }, (w: string) => w)
      }
      .width('100%')

      ForEach(this.snap.weeks, (week: CalCell[], wi: number) => {
        Row({ space: 6 }) {
          ForEach(week, (c: CalCell, ci: number) => {
            if (c.day === 0) {
              // 与桌面版一致：月初 / 月末占位格用淡色块补齐，避免漏白洞
              Column()
                .layoutWeight(1)
                .aspectRatio(DAY_CELL_ASPECT)
                .backgroundColor('#F8FAFC')
                .border({ width: 1, color: '#EEF0F4' })
                .borderRadius(9)
            } else {
              DayCell({
                num: c.day,
                midText: c.midText,
                hoursText: c.hoursText,
                selected: c.day === this.snap.selDay,
                bg: dayPaletteOf(c.status).bg,
                fg: dayPaletteOf(c.status).fg,
                weekendEmpty: c.weekend && c.status.length === 0,
                // 月份锁定：点格子没反应（右侧 chips / 输入框也已禁用）
                disabled: this.locked,
                onPick: () => this.onPickDay(c.day)
              })
                .layoutWeight(1)
            }
            // ⚠ key 必须带索引：月初多个占位格 day 都是 0，否则 key 重复会被丢弃
          }, (c: CalCell, ci: number) => `${ci}-${this.cellKey(c)}`)
        }
        .width('100%')
      }, (week: CalCell[], wi: number) => `${wi}-${this.rowKey(week)}`)

      Flex({ wrap: FlexWrap.Wrap }) {
        ForEach(DAY_PALETTES, (p: DayPalette) => {
          Text(p.status)
            .fontSize(11)
            .fontWeight(FontWeight.Medium)
            .fontColor(p.fg)
            .backgroundColor(p.bg)
            .borderRadius(6)
            .padding({ left: 8, right: 8, top: 2, bottom: 2 })
            .margin({ right: 6, top: 4 })
        }, (p: DayPalette) => p.status)
      }
      .width('100%')
    }
    .width('100%')
    .padding({ left: 14, right: 14, top: 12, bottom: 12 })
    .alignItems(HorizontalAlign.Start)
    .backgroundColor(BG_CARD)
    .borderRadius(12)
  }

  @Builder
  dayPanel() {
    Column({ space: 10 }) {
      // 标题行：`1 日 · 周二（周末）` + 右侧 `2026-12-01`（与桌面版 panel_title / panel_sub 一致）
      Row() {
        Text(this.snap.selTitle)
          .fontSize(15)
          .fontWeight(FontWeight.Bold)
          .fontColor(C_TEXT)
        Blank()
        Text(this.snap.selDate).fontSize(11).fontColor(C_HINT)
      }
      .width('100%')
      .alignItems(VerticalAlign.Center)

      Text('出勤状态').fontSize(11).fontColor(C_LABEL).width('100%')

      // 4 列等宽：未填 / 上班 / 休息 / 事假；病假 / 婚假 / 丧假 / 产假；年假 / 其他
      Row({ space: 6 }) {
        Chip({
          label: '未填', centered: true,
          active: this.snap.selStatus.length === 0,
          disabled: this.locked, onTap: () => this.onStatus('')
        }).layoutWeight(1)
        ForEach(STATUS_LABELS.slice(0, 3), (s: string) => {
          Chip({
            label: s, centered: true, active: this.chipActive(s),
            disabled: this.locked, onTap: () => this.onStatus(s)
          }).layoutWeight(1)
        }, (s: string) => `r0-${s}-${this.chipActive(s)}`)
      }
      .width('100%')

      Row({ space: 6 }) {
        ForEach(STATUS_LABELS.slice(3, 7), (s: string) => {
          Chip({
            label: s, centered: true, active: this.chipActive(s),
            disabled: this.locked, onTap: () => this.onStatus(s)
          }).layoutWeight(1)
        }, (s: string) => `r1-${s}-${this.chipActive(s)}`)
      }
      .width('100%')

      Row({ space: 6 }) {
        ForEach(STATUS_LABELS.slice(7), (s: string) => {
          Chip({
            label: s, centered: true, active: this.chipActive(s),
            disabled: this.locked, onTap: () => this.onStatus(s)
          }).layoutWeight(1)
        }, (s: string) => `r2-${s}-${this.chipActive(s)}`)
        Blank().layoutWeight(1)
        Blank().layoutWeight(1)
      }
      .width('100%')

      // 加班 + / 请假 - 并排（与桌面版 hrow 一致）
      Row({ space: 10 }) {
        Column({ space: 3 }) {
          Text('加班 +').fontSize(11).fontColor(C_LABEL).width('100%')
          Row({ space: 6 }) {
            TextInput({ text: this.selOt })
              .type(InputType.NUMBER_DECIMAL)
              .height(32)
              .fontSize(13)
              .layoutWeight(1)
              .enabled(!this.locked)
              .onChange((v: string) => this.onOt(v))
            Text('小时').fontSize(11).fontColor(C_HINT)
          }
          .width('100%')
        }
        .layoutWeight(1)
        .alignItems(HorizontalAlign.Start)

        Column({ space: 3 }) {
          Text('请假 -').fontSize(11).fontColor(C_LABEL).width('100%')
          Row({ space: 6 }) {
            TextInput({ text: this.selLeave })
              .type(InputType.NUMBER_DECIMAL)
              .height(32)
              .fontSize(13)
              .layoutWeight(1)
              .enabled(!this.locked)
              .onChange((v: string) => this.onLeave(v))
            Text('小时').fontSize(11).fontColor(C_HINT)
          }
          .width('100%')
        }
        .layoutWeight(1)
        .alignItems(HorizontalAlign.Start)
      }
      .width('100%')
      .alignItems(VerticalAlign.Top)

      // 标记：下拉框（与桌面版 QComboBox 一致）
      Column({ space: 3 }) {
        Text('标记').fontSize(11).fontColor(C_LABEL).width('100%')
        Select(this.markOptions())
          .selected(this.snap.selMark)
          .value(this.markLabel())
          .font({ size: 12 })
          .width('100%')
          .height(32)
          .enabled(!this.locked)
          .onSelect((index: number, value?: string) => this.onMark(index))
      }
      .width('100%')
      .alignItems(HorizontalAlign.Start)
    }
    .width('100%')
    .padding(16)
    .alignItems(HorizontalAlign.Start)
    .backgroundColor(BG_CARD)
    .borderRadius(12)
  }
}
