//+------------------------------------------------------------------+
//| ForexBotBridge.mq5                                               |
//| MT5 EA: send snapshots to local Python server via HTTP           |
//+------------------------------------------------------------------+
#property strict

#include <Trade/Trade.mqh>

input string         InpSymbols      = "EURUSD,GBPUSD";
input ENUM_TIMEFRAMES InpTimeframe   = PERIOD_M5;
input int            InpBars         = 200;
input string         InpURL          = "http://127.0.0.1:5001/scan";
input int            InpTimeoutMs    = 3000;
input ulong          InpMagic        = 20260131;
input int            InpSlippagePts  = 20;

string   g_symbols[];
datetime g_last_bar[];
int      g_symbols_count = 0;
CTrade   g_trade;

//--- utility: trim spaces
string Trim(string s)
{
   StringTrimLeft(s);
   StringTrimRight(s);
   return s;
}

//--- parse CSV symbols
int ParseSymbols(string csv, string &out[])
{
   string parts[];
   int n = StringSplit(csv, ',', parts);
   if(n <= 0) return 0;
   ArrayResize(out, n);
   int count = 0;
   for(int i=0; i<n; i++)
   {
      string sym = Trim(parts[i]);
      if(StringLen(sym) == 0) continue;
      out[count++] = sym;
   }
   ArrayResize(out, count);
   return count;
}

//--- JSON helpers
string JsonEscape(string s)
{
   s = StringReplace(s, "\\", "\\\\");
   s = StringReplace(s, "\"", "\\\"");
   return s;
}

string JsonKV(string key, string val, bool quote=true)
{
   if(quote)
      return "\"" + key + "\":\"" + JsonEscape(val) + "\"";
   return "\"" + key + "\":" + val;
}

//--- build snapshot JSON
string BuildSnapshot()
{
   string json = "{";
   json += JsonKV("timestamp", TimeToString(TimeTradeServer(), TIME_DATE|TIME_SECONDS)) + ",";
   json += JsonKV("timeframe", EnumToString(InpTimeframe)) + ",";

   // account
   double balance = AccountInfoDouble(ACCOUNT_BALANCE);
   double equity  = AccountInfoDouble(ACCOUNT_EQUITY);
   long leverage  = AccountInfoInteger(ACCOUNT_LEVERAGE);
   string acc_ccy = AccountInfoString(ACCOUNT_CURRENCY);
   json += "\"account\":{";
   json += JsonKV("balance", DoubleToString(balance, 2), false) + ",";
   json += JsonKV("equity", DoubleToString(equity, 2), false) + ",";
   json += JsonKV("leverage", IntegerToString((int)leverage), false) + ",";
   json += JsonKV("currency", acc_ccy) + "},";

   // positions
   json += "\"positions\":[";
   bool first_pos = true;
   int total = PositionsTotal();
   for(int i=0; i<total; i++)
   {
      ulong ticket = PositionGetTicket(i);
      if(!PositionSelectByTicket(ticket))
         continue;
      if(!first_pos) json += ",";
      string sym = PositionGetString(POSITION_SYMBOL);
      int type = (int)PositionGetInteger(POSITION_TYPE);
      double vol = PositionGetDouble(POSITION_VOLUME);
      double price_open = PositionGetDouble(POSITION_PRICE_OPEN);
      double sl = PositionGetDouble(POSITION_SL);
      double tp = PositionGetDouble(POSITION_TP);
      json += "{";
      json += "\"ticket\":" + (string)ticket + ",";
      json += JsonKV("symbol", sym) + ",";
      json += JsonKV("type", IntegerToString(type), false) + ",";
      json += JsonKV("volume", DoubleToString(vol, 2), false) + ",";
      json += JsonKV("price_open", DoubleToString(price_open, 5), false) + ",";
      json += JsonKV("sl", DoubleToString(sl, 5), false) + ",";
      json += JsonKV("tp", DoubleToString(tp, 5), false);
      json += "}";
      first_pos = false;
   }
   json += "],";

   // symbols
   json += "\"symbols\":[";
   bool first_sym = true;
   for(int i=0; i<g_symbols_count; i++)
   {
      string sym = g_symbols[i];
      if(!SymbolSelect(sym, true))
      {
         Print("symbol_select_failed: ", sym);
         continue;
      }
      MqlTick tick;
      if(!SymbolInfoTick(sym, tick))
      {
         Print("no_tick: ", sym);
         continue;
      }
      MqlRates rates[];
      int copied = CopyRates(sym, InpTimeframe, 1, InpBars, rates);
      if(copied <= 0)
      {
         Print("no_bars: ", sym);
         continue;
      }

      if(!first_sym) json += ",";
      json += "{";
      json += JsonKV("symbol", sym) + ",";

      // tick
      json += "\"tick\":{";
      json += JsonKV("bid", DoubleToString(tick.bid, (int)SymbolInfoInteger(sym, SYMBOL_DIGITS)), false) + ",";
      json += JsonKV("ask", DoubleToString(tick.ask, (int)SymbolInfoInteger(sym, SYMBOL_DIGITS)), false) + ",";
      json += JsonKV("time", TimeToString(tick.time, TIME_DATE|TIME_SECONDS));
      json += "},";

      // info
      int digits = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
      double point = SymbolInfoDouble(sym, SYMBOL_POINT);
      double tick_size = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
      double tick_value = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE);
      double contract_size = SymbolInfoDouble(sym, SYMBOL_TRADE_CONTRACT_SIZE);
      double vol_min = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
      double vol_max = SymbolInfoDouble(sym, SYMBOL_VOLUME_MAX);
      double vol_step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP);

      json += "\"info\":{";
      json += JsonKV("digits", IntegerToString(digits), false) + ",";
      json += JsonKV("point", DoubleToString(point, digits), false) + ",";
      json += JsonKV("tick_size", DoubleToString(tick_size, digits), false) + ",";
      json += JsonKV("tick_value", DoubleToString(tick_value, 2), false) + ",";
      json += JsonKV("contract_size", DoubleToString(contract_size, 2), false) + ",";
      json += JsonKV("volume_min", DoubleToString(vol_min, 2), false) + ",";
      json += JsonKV("volume_max", DoubleToString(vol_max, 2), false) + ",";
      json += JsonKV("volume_step", DoubleToString(vol_step, 2), false);
      json += "},";

      // bars
      json += "\"bars\":[";
      for(int b=0; b<copied; b++)
      {
         if(b>0) json += ",";
         json += "{";
         json += JsonKV("time", TimeToString(rates[b].time, TIME_DATE|TIME_SECONDS)) + ",";
         json += JsonKV("open", DoubleToString(rates[b].open, digits), false) + ",";
         json += JsonKV("high", DoubleToString(rates[b].high, digits), false) + ",";
         json += JsonKV("low", DoubleToString(rates[b].low, digits), false) + ",";
         json += JsonKV("close", DoubleToString(rates[b].close, digits), false) + ",";
         json += JsonKV("volume", IntegerToString((int)rates[b].tick_volume), false);
         json += "}";
      }
      json += "]";

      json += "}";
      first_sym = false;
   }
   json += "]";
   json += "}";
   return json;
}

string HttpPost(string payload)
{
   char post_data[];
   char result[];
   string headers = "Content-Type: application/json\r\n";

   StringToCharArray(payload, post_data);
   ResetLastError();
   int code = WebRequest("POST", InpURL, headers, InpTimeoutMs, post_data, result, headers);
   if(code == -1)
   {
      int err = GetLastError();
      Print("WebRequest failed. err=", err);
      return "";
   }
   if(code < 200 || code >= 300)
   {
      Print("HTTP error: ", code);
      return "";
   }
   string response = CharArrayToString(result);
   return response;
}

bool JsonGetStringValue(string json, string key, string &value)
{
   string pattern = "\"" + key + "\"";
   int pos = StringFind(json, pattern);
   if(pos < 0) return false;
   int colon = StringFind(json, ":", pos + StringLen(pattern));
   if(colon < 0) return false;
   int start = colon + 1;
   int len = StringLen(json);
   while(start < len)
   {
      ushort ch = StringGetCharacter(json, start);
      if(ch != ' ' && ch != '\r' && ch != '\n' && ch != '\t') break;
      start++;
   }
   if(start >= len || StringGetCharacter(json, start) != '"') return false;
   start++;
   int end = StringFind(json, "\"", start);
   if(end < 0) return false;
   value = StringSubstr(json, start, end - start);
   return true;
}

bool JsonGetDoubleValue(string json, string key, double &value)
{
   string pattern = "\"" + key + "\"";
   int pos = StringFind(json, pattern);
   if(pos < 0) return false;
   int colon = StringFind(json, ":", pos + StringLen(pattern));
   if(colon < 0) return false;
   int start = colon + 1;
   int len = StringLen(json);
   while(start < len)
   {
      ushort ch = StringGetCharacter(json, start);
      if(ch != ' ' && ch != '\r' && ch != '\n' && ch != '\t') break;
      start++;
   }
   int end = start;
   while(end < len)
   {
      ushort ch = StringGetCharacter(json, end);
      if(ch == ',' || ch == '}' || ch == ']') break;
      end++;
   }
   string num = StringSubstr(json, start, end - start);
   value = StringToDouble(num);
   return true;
}

void ProcessResponse(string response)
{
   string action, symbol, comment;
   double volume=0, sl=0, tp=0;

   if(!JsonGetStringValue(response, "action", action))
   {
      Print("response_missing_action: ", response);
      return;
   }
   if(action == "none")
      return;

   JsonGetStringValue(response, "symbol", symbol);
   JsonGetDoubleValue(response, "volume", volume);
   JsonGetDoubleValue(response, "sl", sl);
   JsonGetDoubleValue(response, "tp", tp);
   JsonGetStringValue(response, "comment", comment);

   if(symbol == "")
   {
      Print("response_missing_symbol");
      return;
   }

   if(!SymbolSelect(symbol, true))
   {
      Print("symbol_not_available: ", symbol);
      return;
   }

   if(PositionSelect(symbol))
   {
      Print("position_exists_skip: ", symbol);
      return;
   }

   double min_lot = SymbolInfoDouble(symbol, SYMBOL_VOLUME_MIN);
   double max_lot = SymbolInfoDouble(symbol, SYMBOL_VOLUME_MAX);
   double step = SymbolInfoDouble(symbol, SYMBOL_VOLUME_STEP);

   double adjusted = MathFloor(volume / step) * step;
   if(adjusted < min_lot) adjusted = min_lot;
   if(adjusted > max_lot) adjusted = max_lot;

   if(adjusted > (volume * 1.2))
   {
      Print("volume_risk_increase_skip: requested=", volume, " adjusted=", adjusted);
      return;
   }

   int digits = (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS);
   sl = NormalizeDouble(sl, digits);
   tp = NormalizeDouble(tp, digits);

   g_trade.SetExpertMagicNumber(InpMagic);
   g_trade.SetDeviationInPoints(InpSlippagePts);

   bool ok = false;
   if(action == "buy")
   {
      double ask = SymbolInfoDouble(symbol, SYMBOL_ASK);
      ok = g_trade.Buy(adjusted, symbol, ask, sl, tp, comment);
   }
   else if(action == "sell")
   {
      double bid = SymbolInfoDouble(symbol, SYMBOL_BID);
      ok = g_trade.Sell(adjusted, symbol, bid, sl, tp, comment);
   }
   else
   {
      Print("unknown_action: ", action);
      return;
   }

   if(!ok)
   {
      Print("trade_failed retcode=", g_trade.ResultRetcode(),
            " desc=", g_trade.ResultRetcodeDescription(),
            " err=", GetLastError());
   }
   else
   {
      Print("trade_ok: ", action, " ", symbol, " vol=", adjusted);
   }
}

void SendSnapshot()
{
   string payload = BuildSnapshot();
   if(payload == "") return;
   string response = HttpPost(payload);
   if(response == "") return;
   ProcessResponse(response);
}

int OnInit()
{
   g_symbols_count = ParseSymbols(InpSymbols, g_symbols);
   ArrayResize(g_last_bar, g_symbols_count);
   for(int i=0; i<g_symbols_count; i++) g_last_bar[i] = 0;

   EventSetTimer(1);
   SendSnapshot();
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason)
{
   EventKillTimer();
}

void OnTimer()
{
   bool new_bar = false;
   for(int i=0; i<g_symbols_count; i++)
   {
      string sym = g_symbols[i];
      if(!SymbolSelect(sym, true))
      {
         Print("symbol_select_failed: ", sym);
         continue;
      }
      datetime bar_time = iTime(sym, InpTimeframe, 1);
      if(bar_time == 0) continue;
      if(g_last_bar[i] < bar_time)
      {
         g_last_bar[i] = bar_time;
         new_bar = true;
      }
   }
   if(new_bar)
      SendSnapshot();
}
