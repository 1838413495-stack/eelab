import type { ThemeConfig } from "antd";

import { tokens } from "./tokens";

const { brand, success, warning, error, info, neutral } = tokens.color;

/**
 * EELab 三端共用 Ant Design 主题。
 *
 * 在应用入口包一层 ConfigProvider 即可：
 *
 * ```tsx
 * import { ConfigProvider } from "antd";
 * import zhCN from "antd/locale/zh_CN";
 * import { eelabTheme } from "@/design/antd-theme";
 * import "@/design/tokens.css";
 * import "@/design/global.css";
 *
 * <ConfigProvider locale={zhCN} theme={eelabTheme}>{children}</ConfigProvider>
 * ```
 */
export const eelabTheme: ThemeConfig = {
  token: {
    colorPrimary: brand.primary,
    colorPrimaryHover: brand.primaryHover,
    colorPrimaryActive: brand.primaryActive,
    colorPrimaryBg: brand.primarySoft,
    colorPrimaryBgHover: brand.primarySoftHover,
    colorPrimaryBorder: brand.primaryBorder,
    colorPrimaryBorderHover: brand.primaryBorderHover,
    colorPrimaryText: brand.primarySoftText,
    colorPrimaryTextHover: brand.primaryHover,
    colorPrimaryTextActive: brand.primaryActive,

    colorSuccess: success.base,
    colorSuccessHover: success.hover,
    colorSuccessActive: success.active,
    colorSuccessBg: success.soft,
    colorSuccessBgHover: success.softHover,
    colorSuccessBorder: success.border,
    colorSuccessBorderHover: success.borderHover,
    colorSuccessText: success.softText,

    colorWarning: warning.base,
    colorWarningHover: warning.hover,
    colorWarningActive: warning.active,
    colorWarningBg: warning.soft,
    colorWarningBgHover: warning.softHover,
    colorWarningBorder: warning.border,
    colorWarningBorderHover: warning.borderHover,
    colorWarningText: warning.softText,

    colorError: error.base,
    colorErrorHover: error.hover,
    colorErrorActive: error.active,
    colorErrorBg: error.soft,
    colorErrorBgHover: error.softHover,
    colorErrorBorder: error.border,
    colorErrorBorderHover: error.borderHover,
    colorErrorText: error.softText,

    colorInfo: info.base,
    colorInfoHover: info.hover,
    colorInfoActive: info.active,
    colorInfoBg: info.soft,
    colorInfoBorder: info.border,
    colorInfoText: info.softText,

    colorLink: brand.primary,
    colorLinkHover: brand.primaryHover,
    colorLinkActive: brand.primaryActive,

    colorText: neutral.textPrimary,
    colorTextSecondary: neutral.textSecondary,
    colorTextTertiary: neutral.textTertiary,
    colorTextQuaternary: neutral.textDisabled,
    colorTextDisabled: neutral.textDisabled,
    colorTextPlaceholder: neutral.textPlaceholder,
    colorTextHeading: neutral.textPrimary,
    colorTextLabel: neutral.textSecondary,
    colorTextLightSolid: neutral.textInverse,

    colorBgLayout: neutral.bgLayout,
    colorBgContainer: neutral.bgContainer,
    colorBgElevated: neutral.bgElevated,
    colorBgSpotlight: neutral.textPrimary,
    colorBgContainerDisabled: neutral.bgDisabled,
    colorBgMask: "rgba(16, 32, 56, 0.45)",
    colorBgTextHover: neutral.bgHover,
    colorBgTextActive: neutral.bgActive,

    colorBorder: neutral.borderControl,
    colorBorderSecondary: neutral.borderSubtle,
    colorBorderDisabled: neutral.borderDisabled,
    colorSplit: neutral.borderSubtle,
    colorFillSecondary: neutral.bgHover,
    colorFillTertiary: neutral.bgLayout,
    colorFillQuaternary: neutral.bgSubtle,
    colorIcon: neutral.textTertiary,
    colorIconHover: neutral.textPrimary,

    fontFamily: tokens.typography.fontFamily,
    fontFamilyCode: tokens.typography.fontFamilyCode,
    fontSize: tokens.typography.fontSize.base,
    fontSizeSM: tokens.typography.fontSize.caption,
    fontSizeLG: tokens.typography.fontSize.md,
    fontSizeXL: tokens.typography.fontSize.lg,
    fontSizeHeading1: tokens.typography.fontSize.h1,
    fontSizeHeading2: tokens.typography.fontSize.h2,
    fontSizeHeading3: tokens.typography.fontSize.h3,
    fontSizeHeading4: tokens.typography.fontSize.xl,
    fontSizeHeading5: tokens.typography.fontSize.md,
    lineHeight: tokens.typography.lineHeight.base,
    lineHeightSM: tokens.typography.lineHeight.tight,
    lineHeightLG: tokens.typography.lineHeight.relaxed,

    borderRadius: tokens.radius.md,
    borderRadiusXS: tokens.radius.xs,
    borderRadiusSM: tokens.radius.sm,
    borderRadiusLG: tokens.radius.lg,

    controlHeight: tokens.layout.controlHeight,
    controlHeightSM: tokens.layout.controlHeightSM,
    controlHeightLG: tokens.layout.controlHeightLG,
    sizeUnit: 4,
    sizeStep: 4,

    boxShadow: tokens.shadow.sm,
    boxShadowSecondary: tokens.shadow.md,
    boxShadowTertiary: tokens.shadow.xs,
    lineWidthFocus: tokens.focus.width,

    motionDurationFast: tokens.motion.duration.fast,
    motionDurationMid: tokens.motion.duration.base,
    motionDurationSlow: tokens.motion.duration.slow,
    motionEaseInOut: tokens.motion.easing,

    wireframe: false,
  },
  components: {
    Layout: {
      bodyBg: neutral.bgLayout,
      headerBg: neutral.bgContainer,
      headerHeight: tokens.layout.headerHeight,
      headerPadding: "0 24px",
      headerColor: neutral.textPrimary,
      siderBg: neutral.bgContainer,
      lightSiderBg: neutral.bgContainer,
      footerBg: neutral.bgLayout,
    },
    Menu: {
      itemColor: neutral.textSecondary,
      itemHoverColor: neutral.textPrimary,
      itemSelectedColor: brand.primarySoftText,
      itemHoverBg: neutral.bgHover,
      itemSelectedBg: brand.primarySoft,
      itemBorderRadius: tokens.radius.md,
      itemHeight: 40,
      itemMarginInline: 8,
      itemMarginBlock: 2,
      iconSize: tokens.icon.md,
      collapsedWidth: 64,
      activeBarBorderWidth: 0,
    },
    Button: {
      fontWeight: tokens.typography.weight.medium,
      defaultBg: neutral.bgContainer,
      defaultColor: neutral.textPrimary,
      defaultBorderColor: neutral.borderControl,
      defaultHoverBg: neutral.bgContainer,
      defaultHoverColor: brand.primary,
      defaultHoverBorderColor: brand.primary,
      defaultActiveBg: brand.primarySoft,
      defaultActiveColor: brand.primaryActive,
      defaultActiveBorderColor: brand.primaryActive,
      primaryColor: neutral.textInverse,
      dangerColor: neutral.textInverse,
      defaultShadow: "none",
      primaryShadow: "none",
      dangerShadow: "none",
    },
    Input: {
      hoverBorderColor: brand.primary,
      activeBorderColor: brand.primary,
      activeShadow: tokens.shadow.focus,
      errorActiveShadow: tokens.shadow.errorFocus,
      warningActiveShadow: "0 0 0 3px rgba(75, 120, 15, 0.16)",
      paddingBlock: 6,
      paddingInline: 12,
      inputFontSize: tokens.typography.fontSize.base,
    },
    Select: {
      optionSelectedBg: brand.primarySoft,
      optionSelectedColor: brand.primarySoftText,
      optionActiveBg: neutral.bgHover,
      selectorBg: neutral.bgContainer,
    },
    Table: {
      headerBg: neutral.bgSubtle,
      headerColor: neutral.textSecondary,
      rowHoverBg: neutral.bgHover,
      rowSelectedBg: brand.primarySoft,
      rowSelectedHoverBg: brand.primarySoftHover,
      borderColor: neutral.borderSubtle,
      headerBorderRadius: tokens.radius.lg,
      cellPaddingBlock: 12,
      cellPaddingInline: 16,
    },
    Card: {
      headerBg: neutral.bgContainer,
      bodyPadding: tokens.space[6],
      headerPadding: tokens.space[6],
      headerHeight: 56,
      headerFontSize: tokens.typography.fontSize.md,
      extraColor: neutral.textSecondary,
      actionsBg: neutral.bgSubtle,
    },
    Form: {
      labelColor: neutral.textSecondary,
      labelFontSize: tokens.typography.fontSize.base,
      labelRequiredMarkColor: error.base,
      itemMarginBottom: tokens.space[5],
      verticalLabelPadding: "0 0 6px",
    },
    Tabs: {
      itemSelectedColor: brand.primary,
      itemHoverColor: brand.primaryHover,
      inkBarColor: brand.primary,
      titleFontSize: tokens.typography.fontSize.base,
    },
    Tag: {
      defaultBg: neutral.bgSubtle,
      defaultColor: neutral.textSecondary,
    },
    Alert: {
      defaultPadding: "12px 16px",
      withDescriptionPadding: "16px",
    },
    Modal: {
      titleFontSize: tokens.typography.fontSize.lg,
      contentBg: neutral.bgContainer,
      headerBg: neutral.bgContainer,
      footerBg: "transparent",
    },
  },
};
