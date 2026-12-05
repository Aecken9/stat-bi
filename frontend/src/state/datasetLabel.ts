import type { components } from '../api/types';
import { DEFAULT_DATASET } from './urlSync';

type Dataset = components['schemas']['Dataset'];

/** The short name the header switcher and the Stat Lab show for a dataset. */
export function datasetLabel(id: string, datasets: readonly Dataset[]): string {
  // The demo's full name does not fit the switcher; the Data view shows it.
  if (id === DEFAULT_DATASET) return 'NovaCart demo';
  const dataset = datasets.find((d) => d.id === id);
  if (!dataset) return id;
  // Two uploads can share a file name; the id tells them apart.
  return datasets.some((other) => other.id !== id && other.name === dataset.name)
    ? `${dataset.name} · ${id.replace(/^upload_/, '')}`
    : dataset.name;
}
