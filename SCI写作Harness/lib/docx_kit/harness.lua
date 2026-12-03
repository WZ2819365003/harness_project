-- harness.lua —— 渲染 Word 时挂的 pandoc Lua 过滤器（W2 · LaTeX→Word；W5 · Markdown 约定写法）。
--
-- 输入两种都认：render_docx.py 的 paper.md（Markdown 约定写法，W5 起的正路），或旧路径直接喂的 flat.tex。
-- `-M harness-layout=ieee|single` 告诉过滤器版式；`-M harness-style=<样式参数文件.json>` 给标签文字
-- （abstract.label / separator、index_terms.label / separator、references.heading）。
--
-- 1. 不静默丢：pandoc 以 latex+raw_tex 读 flat.tex 时，认不得的命令/环境成了 RawInline/RawBlock，docx 写出器默认把它们扔掉。
--    这里改成**原样可见的文字**，check_docx 的 docx_unresolved_command 才拦得住。例外两类：段内的 \label{X} → 空 Span（id=X，
--    docx 里就是书签）；只管版面的命令（\centering、\maketitle、\vspace{…} …）→ 去掉。
-- 2. 段落样式：摘要 / Index Terms / 参考文献段套 custom-style（Abstract / Index Terms / Bibliography，样式由样式参数文件生成
--    进 reference.docx）。Markdown：`::: abstract`、`::: index-terms` 围栏块（段首加回「***Abstract***—」标签），参考文献节
--    （id harness-references / class references / 标题文字 = references.heading）后的编号列表 → 每条一段「[n] 正文」。
--    LaTeX：flatten 在段首挂的 \label{harness-abstract} / \label{harness-indexterms} 标记。
-- 3. 陈列公式式号（Markdown）：`$$ … $$ {#eq:n}` 与行内 `\tag{n}` → 公式末尾 ` \qquad (n)`（ieee_layout 再换成 Word 原生编号，
--    单栏版就留在公式末尾）。
-- 4. 版式标记：`[首词]{.dropcap}` 与 `::: wide`（Markdown）→ harness-dropcap-N / harness-wide-begin|end-N 标记；
--    ieee 版式保留给 ieee_layout 后处理（用完即删），其余版式去掉（标记段整段删，不留空段）。

local function is_tex(fmt)
  return fmt == 'latex' or fmt == 'tex'
end

local LAYOUT_ONLY = {
  centering = true, maketitle = true, noindent = true, indent = true, par = true, relax = true,
  protect = true, clearpage = true, newpage = true, pagebreak = true, smallskip = true, medskip = true,
  bigskip = true, vfill = true, hfill = true, nobreak = true, allowbreak = true, phantomsection = true,
  vspace = true, hspace = true,
}

-- '\label{X}' → 空 Span（id = X）：docx 写出器据此生成书签（段首锚点 P_<id>、harness-* 样式标记都走这里）。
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

-- ——— 陈列公式式号（Markdown 约定）———

local function tag_to_number(t)
  return (t:gsub('%s*\\tag%s*{%s*([^{}]-)%s*}', ' \\qquad (%1)'))
end

function Math(el)
  if el.mathtype == 'DisplayMath' and el.text:find('\\tag') then
    el.text = tag_to_number(el.text)
    return el
  end
  return nil
end

local function blank(il)
  return il and (il.t == 'Space' or il.t == 'SoftBreak')
end

local DROPCAP_N = 0

function Inlines(inlines)
  local out = pandoc.List()
  local i = 1
  while i <= #inlines do
    local il = inlines[i]
    if il.t == 'Math' and il.mathtype == 'DisplayMath' then
      -- `$$ … $$ {#eq:n}`：式号标记紧跟公式（中间最多一个空白）
      local j = i + 1
      if blank(inlines[j]) then
        j = j + 1
      end
      local mark = inlines[j]
      local num = mark and mark.t == 'Str' and mark.text:match('^{#eq:([%w%-%.]+)}$')
      if num then
        out:insert(pandoc.Math('DisplayMath', il.text:gsub('%s+$', '') .. ' \\qquad (' .. num .. ')'))
        i = j + 1
      else
        out:insert(il)
        i = i + 1
      end
    elseif il.t == 'Span' and il.classes:includes('dropcap') then
      DROPCAP_N = DROPCAP_N + 1
      out:insert(pandoc.Span({}, pandoc.Attr('harness-dropcap-' .. DROPCAP_N)))
      out:extend(il.content)
      out:insert(pandoc.Span({}, pandoc.Attr('harness-dropcap-' .. DROPCAP_N .. '-end')))
      i = i + 1
    else
      out:insert(il)
      i = i + 1
    end
  end
  return out
end

-- ——— 样式参数（标签文字）———

local function read_style(meta)
  local p = meta['harness-style'] and pandoc.utils.stringify(meta['harness-style']) or ''
  if p == '' then
    return {}
  end
  local fh = io.open(p, 'r')
  if not fh then
    error('harness.lua: 读不了样式参数文件 ' .. p)
  end
  local text = fh:read('a')
  fh:close()
  return pandoc.json.decode(text, false)
end

local function label_of(style, key, default)
  local sec = style[key] or {}
  return sec.label or default, sec.separator or '\u{2014}'
end

-- ——— 摘要 / Index Terms（LaTeX 标记）———

local MARKERS = {
  ['harness-abstract'] = 'Abstract',
  ['harness-indexterms'] = 'Index Terms',
}

-- 段首的空 Span（书签锚点）不算正文：它后面的空白照样去掉。
function MARKER_OR_ANCHOR(il)
  return #il.content == 0 and il.identifier ~= ''
end

local function is_anchor(il)
  return il.t == 'Span' and #il.content == 0 and il.identifier ~= ''
end

-- 段里有没有标记 Span；有就去掉它并返回样式名。
local function take_marker(para)
  local style = nil
  local kept = {}
  for _, il in ipairs(para.content) do
    if il.t == 'Span' and MARKERS[il.identifier] then
      style = MARKERS[il.identifier]
    else
      table.insert(kept, il)
    end
  end
  if style then
    -- 标记 Span 之后紧跟的软换行/空格去掉；「Abstract—」「Index Terms—」的破折号后面也不留空格
    -- （pandoc 不按 TeX 的 `%` 吃掉行尾换行，源里换了行就会多一个空格）
    local out = {}
    local prev_dash = true
    for _, il in ipairs(kept) do
      local b = il.t == 'SoftBreak' or il.t == 'Space'
      if not (b and prev_dash) then
        table.insert(out, il)
      end
      if not b then
        prev_dash = il.t == 'Str' and il.text:sub(-3) == '\u{2014}'
          or (il.t == 'Span' and MARKER_OR_ANCHOR(il))
      end
    end
    para.content = out
  end
  return style
end

-- Markdown 的 `::: abstract` / `::: index-terms`：段首（书签锚点之后）加回「***标签***—」
local function labelled(div, label, sep)
  local first = div.content[1]
  if not first or (first.t ~= 'Para' and first.t ~= 'Plain') then
    return
  end
  local out = pandoc.List()
  local i = 1
  while i <= #first.content and (is_anchor(first.content[i]) or blank(first.content[i])) do
    if is_anchor(first.content[i]) then
      out:insert(first.content[i])
    end
    i = i + 1
  end
  out:insert(pandoc.Strong({ pandoc.Emph(pandoc.Inlines(label)) }))
  out:insert(pandoc.Str(sep))
  for k = i, #first.content do
    out:insert(first.content[k])
  end
  first.content = out
end

-- ——— 版式标记 ———

local function is_layout_marker(id)
  return id:match('^harness%-dropcap%-') ~= nil or id:match('^harness%-wide%-') ~= nil
end

local function strip_layout_markers(doc)
  return doc:walk({
    Span = function(s)
      if #s.content == 0 and is_layout_marker(s.identifier) then
        return {}
      end
    end,
    Para = function(p)
      if #p.content == 0 then
        return {}
      end
    end,
  })
end

local function refs_header(b, heading)
  if b.t ~= 'Header' then
    return false
  end
  if b.identifier == 'harness-references' or b.classes:includes('references') then
    return true
  end
  return heading ~= nil and pandoc.utils.stringify(b.content):lower() == heading:lower()
end

function Pandoc(doc)
  local layout = doc.meta['harness-layout'] and pandoc.utils.stringify(doc.meta['harness-layout']) or ''
  local style = read_style(doc.meta)
  doc.meta['harness-style'] = nil
  local abs_label, abs_sep = label_of(style, 'abstract', 'Abstract')
  local kw_label, kw_sep = label_of(style, 'index_terms', 'Index Terms')
  local heading = (style.references or {}).heading
  local out = {}
  local in_refs = false
  local wide_n = 0
  local function block(b)
    if b.t == 'Header' and refs_header(b, heading) then
      in_refs = true
      table.insert(out, b)
    elseif b.t == 'OrderedList' and in_refs then
      local n = b.listAttributes.start or 1
      for _, item in ipairs(b.content) do
        local inl = pandoc.List({ pandoc.Str('[' .. n .. ']\u{00a0}') })
        for bi, ib in ipairs(item) do
          if ib.t == 'Para' or ib.t == 'Plain' then
            if bi > 1 then
              inl:insert(pandoc.Space())
            end
            inl:extend(ib.content)
          end
        end
        table.insert(out, pandoc.Div({ pandoc.Para(inl) }, { ['custom-style'] = 'Bibliography' }))
        n = n + 1
      end
    elseif b.t == 'Para' and in_refs then
      table.insert(out, pandoc.Div({ b }, { ['custom-style'] = 'Bibliography' }))
    elseif b.t == 'Div' and b.classes:includes('abstract') then
      labelled(b, abs_label, abs_sep)
      table.insert(out, pandoc.Div(b.content, { ['custom-style'] = 'Abstract' }))
    elseif b.t == 'Div' and (b.classes:includes('index-terms') or b.classes:includes('keywords')) then
      labelled(b, kw_label, kw_sep)
      table.insert(out, pandoc.Div(b.content, { ['custom-style'] = 'Index Terms' }))
    elseif b.t == 'Div' and b.classes:includes('wide') then
      wide_n = wide_n + 1
      table.insert(out, pandoc.Para({ pandoc.Span({}, pandoc.Attr('harness-wide-begin-' .. wide_n)) }))
      for _, inner in ipairs(b.content) do
        block(inner)
      end
      table.insert(out, pandoc.Para({ pandoc.Span({}, pandoc.Attr('harness-wide-end-' .. wide_n)) }))
    elseif b.t == 'Para' then
      local st = take_marker(b)
      if st then
        table.insert(out, pandoc.Div({ b }, { ['custom-style'] = st }))
      else
        table.insert(out, b)
      end
    else
      table.insert(out, b)
    end
  end
  for _, b in ipairs(doc.blocks) do
    block(b)
  end
  doc.blocks = out
  if layout ~= 'ieee' then
    doc = strip_layout_markers(doc)
  end
  return doc
end
