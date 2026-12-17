import { fireEvent, render, screen } from "@testing-library/react";
import { Workbook } from "exceljs";
import { expect, it, vi } from "vitest";
import XlsxPreview from "@/components/chat/preview/previewers/XlsxPreview";
import { apiFetch } from "@/lib/api";

vi.mock("@/lib/api", () => ({ apiFetch: vi.fn() }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

it("opens a real XLSX in the browser and switches between worksheets", async () => {
  const workbook = new Workbook();
  workbook.addWorksheet("Spring").addRow(["Algebra", 32]);
  workbook.addWorksheet("Autumn").addRow(["Geometry", 47]);
  const bytes = await workbook.xlsx.writeBuffer();
  vi.mocked(apiFetch).mockResolvedValueOnce(new Response(new Uint8Array(bytes)));
  render(<XlsxPreview url="/files/courses.xlsx" />);
  expect(await screen.findByText("Algebra")).toBeVisible();
  expect(screen.getByText("32")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Autumn" }));
  expect(screen.getByText("Geometry")).toBeVisible();
  expect(screen.getByText("47")).toBeVisible();
  expect(screen.queryByText("Algebra")).toBeNull();
});
