/* 开发模式占位：npm run dev 时保证窗口存在该脚本。
 * 构建后由 tools/build_pwa_site.py 覆盖为静态模式配置（PANEL_MODE = 'static'）。 */
window.PANEL_MODE = 'live';
window.PANEL_DATA_URL = './data/mobile.json';
