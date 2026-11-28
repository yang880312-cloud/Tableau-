/**
 * Google Apps Script backend for Mobile-First TAIFEX Buy Put Decision Panel.
 * Fail-Closed design: any fetch/parse error or stale data (> 4 days) blocks entry.
 */

const GITHUB_OWNER = 'yang880312-cloud';
const GITHUB_REPO = 'Tableau-';
const GITHUB_BRANCH = 'feat/daily-automation-gas';
const SIGNAL_PATH = 'data/daily_signal.json';
const MAX_STALE_DAYS = 4;

function doGet() {
  return HtmlService.createHtmlOutputFromFile('Index')
    .setTitle('台指期權盤前決策面板')
    .addMetaTag('viewport', 'width=device-width, initial-scale=1, viewport-fit=cover');
}

function getDailySignal() {
  const rawUrl =
    'https://raw.githubusercontent.com/' +
    GITHUB_OWNER +
    '/' +
    GITHUB_REPO +
    '/' +
    GITHUB_BRANCH +
    '/' +
    SIGNAL_PATH +
    '?t=' +
    Date.now();

  try {
    const resp = UrlFetchApp.fetch(rawUrl, { muteHttpExceptions: true });
    const code = resp.getResponseCode();
    if (code !== 200) {
      return {
        ok: false,
        error: '資料過期或異常，禁止進場（GitHub HTTP ' + code + '）',
      };
    }

    const data = JSON.parse(resp.getContentText());
    const requiredKeys = [
      'updated_at_tw',
      'us_date',
      'tw_prev_date',
      'sox_return',
      'prev_tx_foreign_net_oi',
      'prev_tx_close',
      'premarket_alert',
      'strategy_spec',
    ];
    for (var i = 0; i < requiredKeys.length; i++) {
      if (data[requiredKeys[i]] === undefined || data[requiredKeys[i]] === null) {
        return {
          ok: false,
          error: '資料過期或異常，禁止進場（缺少欄位: ' + requiredKeys[i] + '）',
        };
      }
    }

    // Check data freshness against Taiwan local date
    const nowTwStr = Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyy-MM-dd');
    const nowMs = new Date(nowTwStr + 'T00:00:00Z').getTime();
    const dataDateMs = new Date(String(data.tw_prev_date) + 'T00:00:00Z').getTime();
    if (isNaN(dataDateMs)) {
      return {
        ok: false,
        error: '資料過期或異常，禁止進場（日期格式錯誤）',
      };
    }

    const ageDays = (nowMs - dataDateMs) / 86400000;
    if (ageDays > MAX_STALE_DAYS) {
      return {
        ok: false,
        error:
          '資料過期或異常，禁止進場（最新台股資料 ' +
          data.tw_prev_date +
          ' 已超過 ' +
          MAX_STALE_DAYS +
          ' 天）',
      };
    }

    return { ok: true, data: data };
  } catch (err) {
    return {
      ok: false,
      error: '資料過期或異常，禁止進場（' + String(err) + '）',
    };
  }
}
