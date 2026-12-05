import PhoneInput from 'react-phone-number-input';
import ru from 'react-phone-number-input/locale/ru.json';
import 'react-phone-number-input/style.css';

/** Поле номера с кодом страны, как в «Новом чате». */
export const PhoneField = ({
  value,
  onChange,
  disabled,
  placeholder = 'Номер телефона',
}: {
  value: string | undefined;
  onChange: (value: string | undefined) => void;
  disabled?: boolean;
  placeholder?: string;
}) => (
  <PhoneInput
    international
    addInternationalOption={false}
    defaultCountry="RU"
    labels={ru}
    value={value}
    placeholder={placeholder}
    disabled={disabled}
    onChange={onChange}
  />
);