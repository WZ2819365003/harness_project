-- to_markdown.lua —— flat.tex → paper.md（W5 · Word = Markdown + 样式参数 + 脚本）。
--
-- export_docx.py 以 `pandoc flat.tex -f latex+raw_tex -t markdown -s --lua-filter to_markdown.lua` 调用：
-- 把 flatten 留下的版式标记换成**人可读可改**的 Markdown 约定写法（render_docx.py 的 harness.lua 再把它们换回来）。
--
-- | flat.tex 里 | paper.md 里 |
-- |---|---|
-- | `\label{P_<id>}`（段首） | `[]{#P_<id>}`（Word 书签，word_diff 靠它对齐段落——别删） |
-- | 摘要段 `\label{harness-abstract}\textbf{\textit{Abstract}}---…` | `::: abstract` 围栏块（「Abstract—」由样式文件的 abstract.label 加回） |
-- | Index Terms 段 | `::: index-terms` 围栏块 |
-- | 陈列公式 `\begin{equation}… \qquad (n)\end{equation}` | `$$ … $$ {#eq:n}`（式号标记紧跟公式，n 就是显示的式号） |
-- | 多行 `align`：每行末 `\qquad (n)` | 行末 `\tag{n}` |
-- | `\IEEEPARstart` 的首词（harness-dropcap-N 标记） | `[首词]{.dropcap}` |
-- | `figure*` / `table*`（harness-wide-begin/end-N 标记段） | `::: wide` 围栏块 |
-- | 参考文献节的「[n] 正文」段 | 编号列表（起始号 = 第一条的 n） |
-- | 引用 `[n]` | 原样 `[n]`（不写成 `\[n\]`） |
-- | 图 `x.png` | `-M harness-image-map=<json>` 给的相对 md 的路径 |
--
-- 认不得的原始 TeX 照旧**原样可见**（同 harness.lua）：check_docx 的 docx_unresolved_command 才拦得住。

local function is_tex(fmt)
  return fmt == 'latex' or fmt == 'tex'
end

local LAYOUT_ONLY = {
  centering = true, maketitle = true, noindent = true, indent = true, par = true, relax = true,
  protect = true, clearpage = true, newpage = true, pagebreak = true, smallskip = true, medskip = true,
  bigskip = true, vfill = true, hfill = true, nobreak = true, allowbreak = true, phantomsection = true,
  vspace = true, hspace = true,
}

local function label_span(text)
  local id = text:match('^\\label%s*{([^{}]*)}%s*$')
  if id then
    return pandoc.Span({}, pandoc.Attr(id))
  end
  return nil
end

local function layout_only(text)
  local name, rest = text:match('^\\(%a+)%*?(.*)$')
  if not name or not LAYOUT_ONLY[name] then
    return false
  end
  rest = rest:gsub('^%s*{[^{}]*}', ''):gsub('^%s*%[[^%]]*%]', '')
  return rest:match('^%s*$') ~= nil
end

local IMAGE_MAP = nil

local function load_image_map(meta)
  local p = meta['harness-image-map'] and pandoc.utils.stringify(meta['harness-image-map']) or ''
  if p == '' then
    return {}
  end
  local fh = io.open(p, 'r')
  if not fh then
    error('to_markdown.lua: 读不了图片路径表 ' .. p)
  end
  local text = fh:read('a')
  fh:close()
  return pandoc.json.decode(text, false)
end

-- ——— 原始 TeX ———

function RawInline(el)
  if not is_tex(el.format) then
    return nil
  end
  local span = label_span(el.text)
  if span then
    return span
  end
  if layout_only(el.text) then
    return {}
  end
  return pandoc.Str(el.text)
end

function RawBlock(el)
  if not is_tex(el.format) then
    return nil
  end
  local span = label_span(el.text)
  if span then
    return pandoc.Para({ span })
  end
  if layout_only(el.text) then
    return {}
  end
  return pandoc.Para({ pandoc.Str(el.text) })
end

-- ——— 陈列公式 ———

local function clean_math(t)
  t = t:gsub('^%s*\\begin%s*{equation%*?}%s*', ''):gsub('%s*\\end%s*{equation%*?}%s*$', '')
  local lines = {}
  for line in (t .. '\n'):gmatch('(.-)\n') do
    if line:match('%S') then
      table.insert(lines, line)
    end
  end
  return table.concat(lines, '\n')
end

local ROWS_ENV = { 'align', 'gather', 'eqnarray', 'alignat', 'flalign' }

local function is_rows(t)
  for _, env in ipairs(ROWS_ENV) do
    if t:find('\\begin%s*{' .. env .. '%*?}') then
      return true
    end
  end
  return false
end

-- 引用 [n]：只由「[数字]」、en dash、逗号与句末标点组成（可带前面的正文字），且没有别的 Markdown 特殊字符
local function citation_str(s)
  if not s:find('%[%d+%]') then
    return false
  end
  if s:find('[%*_`\\<>%$@#%^|{}]') then
    return false
  end
  if s:find('%][%(%[{:]') then
    return false
  end
  local rest = s:gsub('%[%d+%]', '')
  return not rest:find('[%[%]]')
end

-- LaTeX 读取器把 `{[}` 这类分组读成无属性的 Span：拆掉外壳并把相邻 Str 并起来（文字不变），引用 [n] 才认得出来
local function flatten_plain(inlines)
  local flat = pandoc.List()
  for _, il in ipairs(inlines) do
    if il.t == 'Span' and il.identifier == '' and #il.classes == 0 and #il.attributes == 0 then
      flat:extend(il.content)
    else
      flat:insert(il)
    end
  end
  local merged = pandoc.List()
  for _, il in ipairs(flat) do
    local last = merged[#merged]
    if il.t == 'Str' and last and last.t == 'Str' then
      merged[#merged] = pandoc.Str(last.text .. il.text)
    else
      merged:insert(il)
    end
  end
  return merged
end

function Inlines(inlines)
  local out = pandoc.List()
  inlines = flatten_plain(inlines)
  for i, il in ipairs(inlines) do
    if il.t == 'Math' and il.mathtype == 'DisplayMath' then
      local t = clean_math(il.text)
      local num = nil
      if is_rows(t) then
        t = t:gsub('%s*\\qquad%s*%((%d+%a?)%)', ' \\tag{%1}')
      else
        local body, n = t:match('^(.-)%s*\\qquad%s*%((%d+%a?)%)%s*$')
        if body then
          t, num = body, n
        end
      end
      out:insert(pandoc.Math('DisplayMath', t))
      if num then
        out:insert(pandoc.Space())
        out:insert(pandoc.Str('{#eq:' .. num .. '}'))
      end
    elseif il.t == 'Str' and citation_str(il.text) then
      out:insert(pandoc.RawInline('markdown', il.text))
    else
      out:insert(il)
    end
  end
  return out
end

-- ——— 首字下沉：harness-dropcap-N … harness-dropcap-N-end → [首词]{.dropcap} ———

local function is_anchor(il)
  return il.t == 'Span' and #il.content == 0 and il.identifier ~= ''
end

local function dropcaps(inlines)
  local out = pandoc.List()
  local i = 1
  while i <= #inlines do
    local il = inlines[i]
    local id = is_anchor(il) and il.identifier or ''
    local n = id:match('^harness%-dropcap%-(%d+)$')
    if n then
      local j = i + 1
      local inner = pandoc.List()
      while j <= #inlines and not (is_anchor(inlines[j]) and inlines[j].identifier == id .. '-end') do
        inner:insert(inlines[j])
        j = j + 1
      end
      out:insert(pandoc.Span(inner, pandoc.Attr('', { 'dropcap' })))
      i = j + 1
    else
      out:insert(il)
      i = i + 1
    end
  end
  return out
end

function Para(p)
  p.content = dropcaps(p.content)
  return p
end

-- 图：去掉 LaTeX 的浮动位置属性与版面命令，Markdown 才写得成 `![题注](图){#fig:x width=…}`
function Figure(fig)
  fig.attributes['latex-placement'] = nil
  return fig
end

-- ——— 摘要 / Index Terms / 参考文献 / 跨栏 / 图片路径（整篇一遍）———

local MARKERS = { ['harness-abstract'] = 'abstract', ['harness-indexterms'] = 'index-terms' }

local function blank(il)
  return il.t == 'Space' or il.t == 'SoftBreak'
end

-- 去掉标记 Span 与段首的「***标签***—」前缀；段首的 P_ 书签锚点留在最前面
local function take_marker(para)
  local cls = nil
  local kept = pandoc.List()
  for _, il in ipairs(para.content) do
    if il.t == 'Span' and MARKERS[il.identifier] then
      cls = MARKERS[il.identifier]
    else
      kept:insert(il)
    end
  end
  if not cls then
    return nil
  end
  local out = pandoc.List()
  local i = 1
  while i <= #kept and (is_anchor(kept[i]) or blank(kept[i])) do
    if is_anchor(kept[i]) then
      out:insert(kept[i])
    end
    i = i + 1
  end
  if i <= #kept and kept[i].t == 'Strong' then
    i = i + 1
    if i <= #kept and kept[i].t == 'Str' then
      local rest = kept[i].text:gsub('^\u{2014}', '')
      if rest == '' then
        i = i + 1
      else
        kept[i] = pandoc.Str(rest)
      end
    end
    while i <= #kept and blank(kept[i]) do
      i = i + 1
    end
  end
  for k = i, #kept do
    out:insert(kept[k])
  end
  para.content = out
  return cls
end

local function only_anchor(b)
  if b.t ~= 'Para' and b.t ~= 'Plain' then
    return nil
  end
  local id = nil
  for _, il in ipairs(b.content) do
    if is_anchor(il) then
      id = il.identifier
    elseif not blank(il) then
      return nil
    end
  end
  return id
end

local function reference_item(b)
  local first = b.content[1]
  if not first or not (first.t == 'Str' or (first.t == 'RawInline' and first.format == 'markdown')) then
    return nil
  end
  local n, rest = first.text:match('^%[(%d+)%][\u{00a0} ]*(.*)$')
  if not n then
    return nil
  end
  local content = pandoc.List()
  if rest ~= '' then
    content:insert(pandoc.Str(rest))
  end
  local k = 2
  if rest == '' then
    while k <= #b.content and blank(b.content[k]) do
      k = k + 1
    end
  end
  for j = k, #b.content do
    content:insert(b.content[j])
  end
  return tonumber(n), content
end

function Pandoc(doc)
  IMAGE_MAP = load_image_map(doc.meta)
  doc.meta['harness-image-map'] = nil
  doc.meta['harness-layout'] = nil
  local out = pandoc.List()
  local in_refs = false
  local refs = pandoc.List()
  local start = nil
  local wide = nil
  local function flush_refs()
    if #refs > 0 then
      out:insert(pandoc.OrderedList(refs, pandoc.ListAttributes(start or 1, 'Decimal', 'Period')))
      refs = pandoc.List()
    end
  end
  local function emit(b)
    if wide then
      wide:insert(b)
    else
      out:insert(b)
    end
  end
  for _, b in ipairs(doc.blocks) do
    local anchor = only_anchor(b)
    if anchor and anchor:match('^harness%-wide%-begin%-') then
      wide = pandoc.List()
    elseif anchor and anchor:match('^harness%-wide%-end%-') then
      out:insert(pandoc.Div(wide or pandoc.List(), pandoc.Attr('', { 'wide' })))
      wide = nil
    elseif b.t == 'Header' and b.identifier == 'harness-references' then
      in_refs = true
      emit(b)
    elseif in_refs and b.t == 'Para' then
      local n, content = reference_item(b)
      if n then
        if #refs == 0 then
          start = n
        end
        refs:insert({ pandoc.Plain(content) })
      else
        flush_refs()
        emit(b)
      end
    elseif b.t == 'Para' then
      local cls = take_marker(b)
      if cls then
        emit(pandoc.Div({ b }, pandoc.Attr('', { cls })))
      else
        emit(b)
      end
    else
      flush_refs()
      emit(b)
    end
  end
  flush_refs()
  if wide then
    out:extend(wide)
  end
  doc.blocks = out
  -- 图片路径：flat.tex 里只写了文件名，改成相对 paper.md 的路径
  doc = doc:walk({
    Image = function(img)
      local mapped = IMAGE_MAP[img.src]
      if mapped then
        img.src = mapped
      end
      return img
    end,
  })
  return doc
end
