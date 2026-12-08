import { requireOptionalNativeModule } from "expo";
import { PermissionsAndroid, Platform } from "react-native";
import { contactLookupFilters, rankContactNumbers, type AndroidContactNumber } from "./androidContactMatches";
import type { AppPhoneAction } from "./androidPhoneCommand";

type PhoneBridge = {
  lookupContactNumbers(filters: string[]): Promise<unknown>;
  openSquare(): Promise<boolean>;
  openCamera(): Promise<boolean>;
  openWifi(): Promise<boolean>;
  openDialer(number: string): Promise<boolean>;
  openSmsDraft(number: string, message: string): Promise<boolean>;
  openAlarm(hour: number, minute: number): Promise<boolean>;
};

/** Call only from an explicit button press on a preview of this exact action. */
export async function openConfirmedPhoneAction(action: AppPhoneAction): Promise<boolean> {
  const module = requireOptionalNativeModule<PhoneBridge>("JarvisPhoneActions");
  if (!module) return false;
  switch (action.kind) {
    case "camera": return module.openCamera();
    case "wifi": return module.openWifi();
    case "dial": return module.openDialer(action.phone);
    case "sms": return module.openSmsDraft(action.phone, action.message);
    case "alarm": return module.openAlarm(action.hours, action.minutes);
  }
}

/** The native bridge has one fixed destination and accepts no package input. */
export async function openAndroidSquare(): Promise<boolean> {
  if (Platform.OS !== "android") return false;
  try {
    const module = requireOptionalNativeModule<PhoneBridge>("JarvisPhoneActions");
    return Boolean(await module?.openSquare?.());
  } catch {
    return false;
  }
}

export type ContactSearchResult =
  | { status: "ok"; entries: AndroidContactNumber[] }
  | { status: "denied" | "blocked" | "unsupported" | "failed" };

/** Runs only after an explicit local contact command or a manual lookup retry. */
export async function findAndroidContactNumbers(name: string): Promise<ContactSearchResult> {
  if (Platform.OS !== "android") return { status: "unsupported" };
  const module = requireOptionalNativeModule<PhoneBridge>("JarvisPhoneActions");
  if (!module?.lookupContactNumbers) return { status: "unsupported" };
  const filters = contactLookupFilters(name);
  if (filters.length === 0) return { status: "ok", entries: [] };
  try {
    const contacts = PermissionsAndroid.PERMISSIONS.READ_CONTACTS;
    if (!(await PermissionsAndroid.check(contacts))) {
      const permission = await PermissionsAndroid.request(contacts, {
        title: "Поиск в контактах",
        message: "Jarvis ищет имя на телефоне. Контакты не передаются на сервер.",
        buttonPositive: "Продолжить",
        buttonNegative: "Отмена",
      });
      if (permission === PermissionsAndroid.RESULTS.NEVER_ASK_AGAIN) return { status: "blocked" };
      if (permission !== PermissionsAndroid.RESULTS.GRANTED) return { status: "denied" };
    }
    return { status: "ok", entries: rankContactNumbers(name, await module.lookupContactNumbers(filters)) };
  } catch {
    return { status: "failed" };
  }
}
