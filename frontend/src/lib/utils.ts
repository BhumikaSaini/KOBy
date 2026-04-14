import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

/**
 * Merge Tailwind CSS classes without conflicts.
 *
 * Combines clsx (for conditional class logic) with tailwind-merge
 * (for de-duplication and last-write-wins resolution of conflicting
 * Tailwind utilities such as "p-2 p-4" → "p-4").
 *
 * @param inputs - Any number of class values (strings, arrays, objects).
 * @returns Merged class string safe to pass to `className`.
 *
 * @example
 * cn("px-4 py-2", isActive && "bg-blue-500", "text-sm")
 * // → "px-4 py-2 bg-blue-500 text-sm"  (when isActive=true)
 */
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
