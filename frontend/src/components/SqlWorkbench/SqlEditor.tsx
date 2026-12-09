import {
  autocompletion,
  type Completion,
  type CompletionContext,
  type CompletionResult,
} from '@codemirror/autocomplete';
import { StandardSQL, sql as sqlLang } from '@codemirror/lang-sql';
import {
  Compartment,
  EditorState,
  Prec,
  StateEffect,
  StateField,
  type Range,
} from '@codemirror/state';
import {
  Decoration,
  EditorView,
  keymap,
  placeholder as cmPlaceholder,
  type DecorationSet,
} from '@codemirror/view';
import { basicSetup } from 'codemirror';
import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useRef,
} from 'react';
import { quoteIdentIfNeeded } from './sqlUtils';
import type { SqlSchemaResponse, WorkingSetItem } from './types';

export interface SqlEditorHandle {
  insertAtCursor: (text: string) => void;
  replaceAll: (text: string) => void;
  focus: () => void;
  jumpToLocation: (line: number, column: number) => void;
}

export interface SqlEditorProps {
  value: string;
  onChange: (nextSql: string) => void;
  onRun: () => void;
  schema: SqlSchemaResponse | null;
  workingSet: WorkingSetItem[];
  errorLine?: number | null;
  errorColumn?: number | null;
}

interface ErrorLocation {
  line: number;
  column: number;
}

const setErrorLocationEffect = StateEffect.define<ErrorLocation | null>();

const errorHighlightField = StateField.define<DecorationSet>({
  create() {
    return Decoration.none;
  },
  update(decorations, tr) {
    if (tr.docChanged) {
      // Clear error highlight as soon as the user edits the SQL.
      return Decoration.none;
    }
    for (const effect of tr.effects) {
      if (effect.is(setErrorLocationEffect)) {
        const loc = effect.value;
        if (!loc || loc.line < 1 || loc.line > tr.state.doc.lines) {
          return Decoration.none;
        }
        const lineInfo = tr.state.doc.line(loc.line);
        const items: Range<Decoration>[] = [
          Decoration.line({ attributes: { class: 'cm-sl-error-line' } }).range(
            lineInfo.from,
          ),
        ];
        const colOffset = Math.max(0, (loc.column ?? 1) - 1);
        const markFrom = Math.min(lineInfo.from + colOffset, lineInfo.to);
        if (markFrom < lineInfo.to) {
          // Highlight the offending token or at least one character.
          const rest = lineInfo.text.slice(markFrom - lineInfo.from);
          const tokenLen = Math.max(
            1,
            /^[A-Za-z0-9_]+|^\S/.exec(rest)?.[0].length ?? 1,
          );
          const markTo = Math.min(markFrom + tokenLen, lineInfo.to);
          items.push(
            Decoration.mark({ class: 'cm-sl-error-token' }).range(
              markFrom,
              markTo,
            ),
          );
        }
        return Decoration.set(items, true);
      }
    }
    return decorations;
  },
  provide: (field) => EditorView.decorations.from(field),
});

const DUCKDB_FUNCTIONS: { label: string; detail: string; apply?: string }[] = [
  { label: 'SUM', detail: 'aggregate', apply: 'SUM(' },
  { label: 'AVG', detail: 'aggregate', apply: 'AVG(' },
  { label: 'COUNT', detail: 'aggregate', apply: 'COUNT(' },
  { label: 'MIN', detail: 'aggregate', apply: 'MIN(' },
  { label: 'MAX', detail: 'aggregate', apply: 'MAX(' },
  { label: 'MEDIAN', detail: 'DuckDB aggregate', apply: 'MEDIAN(' },
  { label: 'QUANTILE_CONT', detail: 'DuckDB quantile', apply: 'QUANTILE_CONT(' },
  { label: 'QUANTILE_DISC', detail: 'DuckDB quantile', apply: 'QUANTILE_DISC(' },
  { label: 'STDDEV_SAMP', detail: 'sample std dev', apply: 'STDDEV_SAMP(' },
  { label: 'STDDEV_POP', detail: 'population std dev', apply: 'STDDEV_POP(' },
  { label: 'VAR_SAMP', detail: 'sample variance', apply: 'VAR_SAMP(' },
  { label: 'CORR', detail: 'correlation', apply: 'CORR(' },
  { label: 'DATE_TRUNC', detail: 'date truncate', apply: 'DATE_TRUNC(' },
  { label: 'DATE_DIFF', detail: 'date difference', apply: 'DATE_DIFF(' },
  { label: 'DATE_PART', detail: 'date part', apply: 'DATE_PART(' },
  { label: 'STRFTIME', detail: 'format date', apply: 'STRFTIME(' },
  { label: 'COALESCE', detail: 'first non-null', apply: 'COALESCE(' },
  { label: 'NULLIF', detail: 'null if equal', apply: 'NULLIF(' },
  { label: 'ROUND', detail: 'round number', apply: 'ROUND(' },
  { label: 'ABS', detail: 'absolute value', apply: 'ABS(' },
  { label: 'CAST', detail: 'type cast', apply: 'CAST(' },
  { label: 'LOWER', detail: 'lowercase text', apply: 'LOWER(' },
  { label: 'UPPER', detail: 'uppercase text', apply: 'UPPER(' },
  { label: 'REGEXP_MATCHES', detail: 'regex match', apply: 'REGEXP_MATCHES(' },
  { label: 'STRING_AGG', detail: 'concatenate strings', apply: 'STRING_AGG(' },
  { label: 'LIST', detail: 'collect list', apply: 'LIST(' },
  { label: 'UNNEST', detail: 'expand list', apply: 'UNNEST(' },
  { label: 'ROW_NUMBER', detail: 'window function', apply: 'ROW_NUMBER() OVER (' },
  { label: 'RANK', detail: 'window function', apply: 'RANK() OVER (' },
  { label: 'DENSE_RANK', detail: 'window function', apply: 'DENSE_RANK() OVER (' },
  { label: 'LAG', detail: 'window lag', apply: 'LAG(' },
  { label: 'LEAD', detail: 'window lead', apply: 'LEAD(' },
  { label: 'RANGE', detail: 'table function', apply: 'RANGE(' },
  { label: 'GENERATE_SERIES', detail: 'table function', apply: 'GENERATE_SERIES(' },
  { label: 'PRAGMA_TABLE_INFO', detail: 'table metadata', apply: "PRAGMA_TABLE_INFO('" },
];

const SQL_KEYWORDS = [
  'SELECT',
  'FROM',
  'WHERE',
  'GROUP BY',
  'ORDER BY',
  'HAVING',
  'LIMIT',
  'OFFSET',
  'JOIN',
  'LEFT JOIN',
  'INNER JOIN',
  'RIGHT JOIN',
  'FULL OUTER JOIN',
  'CROSS JOIN',
  'ON',
  'USING',
  'AS',
  'AND',
  'OR',
  'NOT',
  'IN',
  'BETWEEN',
  'IS NULL',
  'IS NOT NULL',
  'DISTINCT',
  'CASE',
  'WHEN',
  'THEN',
  'ELSE',
  'END',
  'WITH',
  'UNION',
  'UNION ALL',
  'ASC',
  'DESC',
  'FILTER (WHERE )',
  'OVER',
  'PARTITION BY',
  'QUALIFY',
  'DESCRIBE',
  'SHOW TABLES',
  'EXPLAIN',
];

/**
 * Extract referenced table names and aliases from the current SQL text
 * (e.g. `FROM vw_channel_funnel AS cf JOIN dim_campaigns c`).
 */
function extractReferencedTables(
  docText: string,
  validTableNames: Set<string>,
): { referencedTables: Set<string>; aliasToTable: Map<string, string> } {
  const referencedTables = new Set<string>();
  const aliasToTable = new Map<string, string>();
  const lowerToCanonical = new Map<string, string>();
  for (const name of validTableNames) {
    lowerToCanonical.set(name.toLowerCase(), name);
  }

  const clauseRe =
    /\b(?:FROM|JOIN)\s+("?[\w]+"?)(?:\s+(?:AS\s+)?([A-Za-z_][A-Za-z0-9_]*))?/gi;
  const nonAliasWords = new Set([
    'WHERE',
    'GROUP',
    'ORDER',
    'HAVING',
    'LIMIT',
    'JOIN',
    'LEFT',
    'RIGHT',
    'INNER',
    'OUTER',
    'FULL',
    'CROSS',
    'ON',
    'USING',
    'UNION',
    'SET',
    'QUALIFY',
  ]);

  let match: RegExpExecArray | null;
  while ((match = clauseRe.exec(docText)) !== null) {
    const rawTable = match[1].replace(/^"|"$/g, '');
    const canonical = lowerToCanonical.get(rawTable.toLowerCase());
    if (!canonical) continue;
    referencedTables.add(canonical);
    const alias = match[2];
    if (alias && !nonAliasWords.has(alias.toUpperCase())) {
      aliasToTable.set(alias.toLowerCase(), canonical);
    }
  }

  return { referencedTables, aliasToTable };
}

function buildSqlTheme() {
  return EditorView.theme({
    '&': {
      height: '100%',
      backgroundColor: 'rgb(var(--sl-bg-surface))',
      color: 'rgb(var(--sl-text-primary))',
      fontSize: '13px',
      fontFamily: 'var(--sl-font-mono)',
    },
    '.cm-scroller': {
      overflow: 'auto',
      fontFamily: 'var(--sl-font-mono)',
      lineHeight: '1.55',
    },
    '.cm-content': {
      padding: '10px 0',
      caretColor: 'rgb(var(--sl-accent))',
    },
    '.cm-gutters': {
      backgroundColor: 'rgb(var(--sl-bg-surface-subtle))',
      color: 'rgb(var(--sl-text-muted))',
      borderRight: '1px solid rgb(var(--sl-border))',
      minWidth: '40px',
    },
    '.cm-activeLine': {
      backgroundColor: 'rgb(var(--sl-accent-subtle) / 0.35)',
    },
    '.cm-activeLineGutter': {
      backgroundColor: 'rgb(var(--sl-accent-subtle) / 0.55)',
      color: 'rgb(var(--sl-accent-text))',
      fontWeight: '600',
    },
    '.cm-selectionBackground, ::selection': {
      backgroundColor: 'rgb(var(--sl-accent) / 0.18)',
    },
    '&.cm-focused': {
      outline: 'none',
    },
    '.cm-sl-error-line': {
      backgroundColor: 'rgb(var(--sl-critical-subtle))',
    },
    '.cm-sl-error-token': {
      textDecoration: 'underline wavy rgb(var(--sl-critical))',
      backgroundColor: 'rgb(var(--sl-critical) / 0.14)',
      borderRadius: '2px',
    },
    '.cm-tooltip.cm-tooltip-autocomplete': {
      backgroundColor: 'rgb(var(--sl-bg-surface))',
      border: '1px solid rgb(var(--sl-border-strong))',
      borderRadius: '6px',
      boxShadow:
        '0 8px 24px -4px rgba(15, 23, 42, 0.12), 0 2px 6px -1px rgba(15, 23, 42, 0.06)',
      fontFamily: 'var(--sl-font-mono)',
      fontSize: '12px',
    },
    '.cm-tooltip-autocomplete ul li[aria-selected]': {
      backgroundColor: 'rgb(var(--sl-accent-subtle))',
      color: 'rgb(var(--sl-accent-text))',
    },
  });
}

export const SqlEditor = forwardRef<SqlEditorHandle, SqlEditorProps>(
  function SqlEditor(
    { value, onChange, onRun, schema, workingSet, errorLine, errorColumn },
    ref,
  ) {
    const containerRef = useRef<HTMLDivElement>(null);
    const viewRef = useRef<EditorView | null>(null);
    const sqlCompartmentRef = useRef(new Compartment());

    // Keep latest callbacks and context in refs so CodeMirror extensions never go stale.
    const onChangeRef = useRef(onChange);
    const onRunRef = useRef(onRun);
    const schemaRef = useRef(schema);
    const workingSetRef = useRef(workingSet);

    onChangeRef.current = onChange;
    onRunRef.current = onRun;
    schemaRef.current = schema;
    workingSetRef.current = workingSet;

    useImperativeHandle(
      ref,
      () => ({
        insertAtCursor(text: string) {
          const view = viewRef.current;
          if (!view) return;
          const { from, to } = view.state.selection.main;
          view.dispatch({
            changes: { from, to, insert: text },
            selection: { anchor: from + text.length },
          });
          view.focus();
        },
        replaceAll(text: string) {
          const view = viewRef.current;
          if (!view) return;
          view.dispatch({
            changes: { from: 0, to: view.state.doc.length, insert: text },
            selection: { anchor: text.length },
          });
          view.focus();
        },
        focus() {
          viewRef.current?.focus();
        },
        jumpToLocation(line: number, column: number) {
          const view = viewRef.current;
          if (!view) return;
          const safeLine = Math.max(1, Math.min(line, view.state.doc.lines));
          const info = view.state.doc.line(safeLine);
          const pos = Math.min(info.from + Math.max(0, column - 1), info.to);
          view.dispatch({
            selection: { anchor: pos },
            effects: EditorView.scrollIntoView(pos, { y: 'center' }),
          });
          view.focus();
        },
      }),
      [],
    );

    useEffect(() => {
      const container = containerRef.current;
      if (!container) return;

      const completionSource = (
        context: CompletionContext,
      ): CompletionResult | null => {
        const currentSchema = schemaRef.current;
        const currentWorkingSet = workingSetRef.current;
        const docText = context.state.doc.toString();
        const beforeCursor = docText.slice(0, context.pos);

        // 1. Qualified column completion after `table.` or `alias.`
        const qualifiedMatch = context.matchBefore(
          /(?:[A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z0-9_]*)$/,
        );
        if (qualifiedMatch && currentSchema) {
          const dotIdx = qualifiedMatch.text.lastIndexOf('.');
          const qualifier = qualifiedMatch.text.slice(0, dotIdx);
          const from = qualifiedMatch.from + dotIdx + 1;

          const validNames = new Set(currentSchema.objects.map((o) => o.name));
          const { aliasToTable } = extractReferencedTables(docText, validNames);
          const resolvedTable =
            aliasToTable.get(qualifier.toLowerCase()) ??
            currentSchema.objects.find(
              (o) => o.name.toLowerCase() === qualifier.toLowerCase(),
            )?.name;

          const obj = currentSchema.objects.find((o) => o.name === resolvedTable);
          if (obj) {
            const wsCols = new Set(
              currentWorkingSet
                .filter((w) => w.table === obj.name)
                .map((w) => w.column),
            );
            const options: Completion[] = obj.columns.map((col) => {
              const inWs = wsCols.has(col.name);
              return {
                label: col.name,
                apply: quoteIdentIfNeeded(col.name),
                type: 'property',
                detail: inWs
                  ? `★ working set · ${col.dtype}`
                  : `${col.role} · ${col.dtype}`,
                boost: inWs ? 95 : 50,
              };
            });
            return { from, options, validFor: /^[A-Za-z0-9_]*$/ };
          }
        }

        const word = context.matchBefore(/[A-Za-z_][A-Za-z0-9_]*/);
        if (!word && !context.explicit) return null;
        const from = word ? word.from : context.pos;
        const prefixBeforeWord = beforeCursor.slice(0, from);

        // 2. After FROM / JOIN: offer tables & views (governed vw_* first)
        if (
          /\b(?:FROM|(?:LEFT|RIGHT|INNER|FULL|CROSS)?\s*(?:OUTER\s+)?JOIN)\s*$/i.test(
            prefixBeforeWord,
          ) &&
          currentSchema
        ) {
          const options: Completion[] = currentSchema.objects.map((obj) => ({
            label: obj.name,
            apply: quoteIdentIfNeeded(obj.name),
            type: obj.kind === 'view' ? 'class' : 'type',
            detail: `${obj.kind} · ${obj.row_count.toLocaleString()} rows`,
            boost: obj.kind === 'view' ? 90 : 60,
          }));
          return { from, options, validFor: /^[A-Za-z0-9_]*$/ };
        }

        // 3. General / SELECT / WHERE / GROUP BY / ORDER BY:
        //    working-set columns first, then referenced table columns, then remaining columns,
        //    plus DuckDB functions & SQL keywords.
        const options: Completion[] = [];
        const seenColumns = new Set<string>();

        for (const item of currentWorkingSet) {
          const dedupeKey = `${item.column.toLowerCase()}::ws`;
          if (seenColumns.has(dedupeKey)) continue;
          seenColumns.add(dedupeKey);
          options.push({
            label: item.column,
            apply: quoteIdentIfNeeded(item.column),
            type: 'property',
            detail: `★ working set · ${item.table}`,
            boost: 98,
          });
        }

        if (currentSchema) {
          const validNames = new Set(currentSchema.objects.map((o) => o.name));
          const { referencedTables } = extractReferencedTables(
            docText,
            validNames,
          );
          const wsColNames = new Set(
            currentWorkingSet.map((w) => w.column.toLowerCase()),
          );

          // Add columns from referenced tables first, then other tables
          for (const obj of currentSchema.objects) {
            const isRef = referencedTables.has(obj.name);
            for (const col of obj.columns) {
              const lowerCol = col.name.toLowerCase();
              if (wsColNames.has(lowerCol)) continue;
              const colKey = `${lowerCol}::${isRef ? 'ref' : 'all'}`;
              if (seenColumns.has(colKey)) continue;
              seenColumns.add(colKey);
              options.push({
                label: col.name,
                apply: quoteIdentIfNeeded(col.name),
                type: 'property',
                detail: `${obj.name} · ${col.dtype}`,
                boost: isRef ? 65 : 28,
              });
            }
          }

          // Also include tables/views at moderate priority
          for (const obj of currentSchema.objects) {
            options.push({
              label: obj.name,
              apply: quoteIdentIfNeeded(obj.name),
              type: obj.kind === 'view' ? 'class' : 'type',
              detail: `${obj.kind} · ${obj.row_count.toLocaleString()} rows`,
              boost: obj.kind === 'view' ? 45 : 35,
            });
          }
        }

        for (const fn of DUCKDB_FUNCTIONS) {
          options.push({
            label: fn.label,
            apply: fn.apply ?? fn.label,
            type: 'function',
            detail: fn.detail,
            boost: 18,
          });
        }

        for (const kw of SQL_KEYWORDS) {
          options.push({
            label: kw,
            type: 'keyword',
            boost: 10,
          });
        }

        return { from, options, validFor: /^[A-Za-z0-9_]*$/ };
      };

      // Keep Tab free for keyboard focus navigation (WCAG 2.1.2 No Keyboard Trap).
      const runKeymap = Prec.highest(
        keymap.of([
          {
            key: 'Mod-Enter',
            run: () => {
              onRunRef.current();
              return true;
            },
          },
        ]),
      );

      const startState = EditorState.create({
        doc: value,
        extensions: [
          runKeymap,
          basicSetup,
          EditorView.contentAttributes.of({
            'aria-label': 'SQL query editor',
          }),
          sqlCompartmentRef.current.of(
            sqlLang({ dialect: StandardSQL, upperCaseKeywords: true }),
          ),
          autocompletion({
            override: [completionSource],
            activateOnTyping: true,
            maxRenderedOptions: 40,
          }),
          errorHighlightField,
          cmPlaceholder('Write a read-only DuckDB SQL query (Ctrl+Enter to run)…'),
          buildSqlTheme(),
          EditorView.updateListener.of((update) => {
            if (update.docChanged) {
              onChangeRef.current(update.state.doc.toString());
            }
          }),
        ],
      });

      const view = new EditorView({
        state: startState,
        parent: container,
      });
      viewRef.current = view;

      return () => {
        view.destroy();
        viewRef.current = null;
      };
      // Mount once; value/schema updates are dispatched imperatively below.
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    // Keep external `value` changes (e.g. switching datasets or opening a trace) synced into CodeMirror.
    useEffect(() => {
      const view = viewRef.current;
      if (!view) return;
      const current = view.state.doc.toString();
      if (current !== value) {
        view.dispatch({
          changes: { from: 0, to: current.length, insert: value },
        });
      }
    }, [value]);

    // Update `@codemirror/lang-sql` schema whenever the active dataset schema loads.
    useEffect(() => {
      const view = viewRef.current;
      if (!view) return;
      const schemaMap: Record<string, string[]> = {};
      if (schema) {
        for (const obj of schema.objects) {
          schemaMap[obj.name] = obj.columns.map((col) => col.name);
        }
      }
      view.dispatch({
        effects: sqlCompartmentRef.current.reconfigure(
          sqlLang({
            dialect: StandardSQL,
            schema: schemaMap,
            upperCaseKeywords: true,
          }),
        ),
      });
    }, [schema]);

    // Apply or clear error line/column highlight when error state changes.
    useEffect(() => {
      const view = viewRef.current;
      if (!view) return;
      if (typeof errorLine === 'number' && errorLine >= 1) {
        const safeLine = Math.min(errorLine, view.state.doc.lines);
        const info = view.state.doc.line(safeLine);
        view.dispatch({
          effects: [
            setErrorLocationEffect.of({
              line: errorLine,
              column: errorColumn ?? 1,
            }),
            EditorView.scrollIntoView(info.from, { y: 'center' }),
          ],
        });
      } else {
        view.dispatch({
          effects: setErrorLocationEffect.of(null),
        });
      }
    }, [errorLine, errorColumn]);

    return (
      <div
        ref={containerRef}
        data-testid="sql-codemirror-editor"
        className="h-48 min-h-[140px] w-full shrink-0 border-b border-border bg-surface lg:h-56"
      />
    );
  },
);
