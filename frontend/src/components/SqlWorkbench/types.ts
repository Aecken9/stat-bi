import type { components } from '../../api/types';

export type Dataset = components['schemas']['Dataset'];
export type SqlSchemaResponse = components['schemas']['SqlSchemaResponse'];
export type SqlSchemaObject = components['schemas']['SqlSchemaObject'];
export type SqlSchemaColumn = components['schemas']['SqlSchemaColumn'];
export type SqlQueryRequest = components['schemas']['SqlQueryRequest'];
export type SqlQueryResponse = components['schemas']['SqlQueryResponse'];
export type SqlResultColumn = components['schemas']['SqlResultColumn'];
export type SqlExportRequest = components['schemas']['SqlExportRequest'];
export type ErrorDetail = components['schemas']['ErrorDetail'];
export type ErrorResponse = components['schemas']['ErrorResponse'];

export type SqlColumnRole = SqlSchemaColumn['role'];

export interface SqlWorkbenchInitialQuery {
  dataset: string;
  sql?: string;
  params?: unknown[];
  label?: string;
}

export interface WorkingSetItem {
  /** Unique key `${table}.${column}` */
  key: string;
  table: string;
  column: string;
  role: SqlColumnRole;
  dtype: string;
}

export interface SqlErrorState {
  code: ErrorDetail['code'] | 'network_error' | 'http_error';
  message: string;
  line?: number | null;
  column?: number | null;
  /** True when a 408 sql_timeout returned rapidly (<1.5s) because the API slot was busy. */
  isBusy?: boolean;
}
