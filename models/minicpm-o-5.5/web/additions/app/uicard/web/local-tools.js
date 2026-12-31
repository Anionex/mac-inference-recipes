/** The browser executes only these named read-only tools. Never evaluate model text. */
export function calculate(expression) {
  if (typeof expression !== 'string' || expression.length > 240)
    throw new Error('请输入不超过 240 个字符的四则运算表达式');
  const source = expression.normalize('NFKC').replace(/[×·]/g, '*').replaceAll('÷','/').replaceAll('−','-');
  const tokens = source.match(/(?:\d+(?:\.\d*)?|\.\d+)|[^\s]/g) || [];
  let i = 0;
  function term() {
    if (tokens[i] === '-' || tokens[i] === '+') {
      const sign = tokens[i++];
      const v = term();
      return sign === '-' ? -v : v;
    }
    if (tokens[i] === '(') {
      ++i;
      const value = sum();
      if (tokens[i++] !== ')') throw new Error('括号不匹配');
      return value;
    }
    const number = tokens[i++];
    if (!number || !/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(number)) throw new Error('请使用数字和四则运算符');
    return Number(number);
  }
  function product() {
    let value = term();
    while (tokens[i] === '*' || tokens[i] === '/') {
      const op = tokens[i++];
      const b = term();
      if (op === '/' && b === 0) throw new Error('除数不能为零');
      value = op === '*' ? value * b : value / b;
    }
    return value;
  }
  function sum() {
    let value = product();
    while (tokens[i] === '+' || tokens[i] === '-') {
      const op = tokens[i++];
      const b = product();
      value = op === '+' ? value + b : value - b;
    }
    return value;
  }
  const result = sum();
  if (i !== tokens.length) throw new Error('只支持数字、括号和四则运算');
  if (!Number.isFinite(result) || Math.abs(result) > Number.MAX_SAFE_INTEGER)
    throw new Error('结果超出本机计算器的数值范围');
  return Number.isInteger(result) ? result : Number(result.toPrecision(15));
}

export function executeLocal(name, args, lang = 'zh', now = new Date()) {
  const en = lang === 'en';
  if (name === 'calculator') {
    const result = calculate(args.expression);
    return {
      content: JSON.stringify({expression:args.expression,result}),
      card: {type:'hint', title:String(result),body:args.expression,tone:'neutral'},
    };
  }
  if (name === 'get_current_time') {
    const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    const date = new Intl.DateTimeFormat(en?'en-GB':'zh-CN',{dateStyle:'full'}).format(now);
    const time = new Intl.DateTimeFormat('en-GB',{timeStyle:'medium',hourCycle:'h23'}).format(now);
    return {
      content: JSON.stringify({date,time,timezone}),
      card: {type:'hint',title:time,body:date+' · '+timezone,tone:'neutral'},
    };
  }
  throw new Error(en?'Unknown local tool':'没有这个本机工具');
}
