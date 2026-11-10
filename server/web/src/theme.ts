import type { GlobalThemeOverrides } from 'naive-ui'

/** One light theme for all standard controls; feature CSS owns layout only. */
export const themeOverrides: GlobalThemeOverrides = {
  common: {
    primaryColor: '#3468db',
    primaryColorHover: '#4779e4',
    primaryColorPressed: '#2858c1',
    primaryColorSuppl: '#3468db',
    infoColor: '#3468db',
    successColor: '#327b5b',
    warningColor: '#a06c24',
    errorColor: '#bc433e',
    textColorBase: '#242a34',
    textColor1: '#242a34',
    textColor2: '#454e5d',
    textColor3: '#687281',
    borderColor: '#e3e6eb',
    borderRadius: '6px',
    fontFamily: "'Segoe UI', 'Microsoft YaHei', sans-serif",
    fontSize: '13px',
    heightMedium: '36px',
    heightSmall: '30px',
  },
  Menu: {
    itemHeight: '36px',
    itemColorActive: '#eaf0fc',
    itemColorActiveHover: '#eaf0fc',
    itemTextColorActive: '#2f60c4',
    itemIconColorActive: '#2f60c4',
    borderRadius: '6px',
  },
  Card: { borderRadius: '12px', paddingMedium: '22px' },
  Table: { thColor: '#f7f8fa', tdPaddingMedium: '13px 18px' },
}
