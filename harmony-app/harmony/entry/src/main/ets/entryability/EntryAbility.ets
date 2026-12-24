import { AbilityConstant, ConfigurationConstant, UIAbility, Want } from '@kit.AbilityKit';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { display, window } from '@kit.ArkUI';

const DOMAIN = 0x0000;
// 最小窗口尺寸（vp），与桌面版 setMinimumSize(1080, 640) 对齐，避免自由窗口被无限缩小
const MIN_WINDOW_WIDTH_VP = 1080;
const MIN_WINDOW_HEIGHT_VP = 640;

export default class EntryAbility extends UIAbility {
  onCreate(want: Want, launchParam: AbilityConstant.LaunchParam): void {
    hilog.info(DOMAIN, 'testTag', '%{public}s', 'Ability onCreate');
  }

  onDestroy(): void {
    hilog.info(DOMAIN, 'testTag', '%{public}s', 'Ability onDestroy');
  }

  onWindowStageCreate(windowStage: window.WindowStage): void {
    // Main window is created, set main page for this ability
    hilog.info(DOMAIN, 'testTag', '%{public}s', 'Ability onWindowStageCreate');

    windowStage.loadContent('pages/Index', (err) => {
      if (err.code) {
        hilog.error(DOMAIN, 'testTag', 'Failed to load the content. Cause: %{public}s', JSON.stringify(err));
        return;
      }
      hilog.info(DOMAIN, 'testTag', 'Succeeded in loading the content.');
      this.applyWindowLimits(windowStage);
    });

    try {
      this.context.getApplicationContext().setColorMode(ConfigurationConstant.ColorMode.COLOR_MODE_NOT_SET);
    } catch (err) {
      hilog.error(DOMAIN, 'testTag', 'Failed to set colorMode. Cause: %{public}s', JSON.stringify(err));
    }
  }

  /** 限制主窗口最小尺寸（setWindowLimits 单位为 px，需按屏幕密度从 vp 换算）。 */
  private applyWindowLimits(windowStage: window.WindowStage): void {
    try {
      const win = windowStage.getMainWindowSync();
      const density = display.getDefaultDisplaySync().densityPixels;
      const limits: window.WindowLimits = {
        minWidth: Math.round(MIN_WINDOW_WIDTH_VP * density),
        minHeight: Math.round(MIN_WINDOW_HEIGHT_VP * density)
      };
      win.setWindowLimits(limits).then((applied: window.WindowLimits) => {
        hilog.info(DOMAIN, 'testTag', 'Window limits applied: %{public}s', JSON.stringify(applied));
      }).catch((err: Error) => {
        hilog.error(DOMAIN, 'testTag', 'Failed to set window limits. Cause: %{public}s', JSON.stringify(err));
      });
    } catch (err) {
      hilog.error(DOMAIN, 'testTag', 'Failed to apply window limits. Cause: %{public}s', JSON.stringify(err));
    }
  }

  onWindowStageDestroy(): void {
    // Main window is destroyed, release UI related resources
    hilog.info(DOMAIN, 'testTag', '%{public}s', 'Ability onWindowStageDestroy');
  }

  onForeground(): void {
    // Ability has brought to foreground
    hilog.info(DOMAIN, 'testTag', '%{public}s', 'Ability onForeground');
  }

  onBackground(): void {
    // Ability has back to background
    hilog.info(DOMAIN, 'testTag', '%{public}s', 'Ability onBackground');
  }
}